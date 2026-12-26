import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

def parse_ma(val):
    if not val or "-" not in val:
        return 0, 0
    m, a = val.split("-")
    return int(m), int(a)

def main():
    # 預設抓美國昨天（對應台灣今天早上打完的比賽），也可手動傳參數 YYYYMMDD
    if len(sys.argv) > 1:
        date_str = sys.argv[1]
    else:
        us_now = datetime.now(timezone.utc) - timedelta(hours=16)
        date_str = us_now.strftime("%Y%m%d")

    sb = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={date_str}")
    events = [e for e in sb.get("events", []) if e.get("status", {}).get("type", {}).get("completed")]

    players = []
    for ev in events:
        summary = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={ev['id']}")
        comp = summary.get("header", {}).get("competitions", [{}])[0]
        competitors = comp.get("competitors", [])
        teams_map = {}
        for c in competitors:
            opp = next((x for x in competitors if x["id"] != c["id"]), {})
            teams_map[c["team"]["abbreviation"]] = {
                "win": bool(c.get("winner")),
                "score": c.get("score", ""),
                "opp": opp.get("team", {}).get("abbreviation", ""),
                "oppScore": opp.get("score", ""),
            }

        for tb in summary.get("boxscore", {}).get("players", []):
            abbr = tb["team"]["abbreviation"]
            tinfo = teams_map.get(abbr, {})
            stats_list = tb.get("statistics", [])
            if not stats_list:
                continue
            labels = stats_list[0].get("labels", [])
            idx = lambda k: labels.index(k) if k in labels else -1

            for ath in stats_list[0].get("athletes", []):
                if ath.get("didNotPlay") or not ath.get("stats"):
                    continue
                s = ath["stats"]
                get_num = lambda k: int(s[idx(k)]) if idx(k) >= 0 and s[idx(k)].lstrip("+-").isdigit() else 0
                fgm, fga = parse_ma(s[idx("FG")] if idx("FG") >= 0 else "0-0")
                tpm, tpa = parse_ma(s[idx("3PT")] if idx("3PT") >= 0 else "0-0")
                pts, reb, ast = get_num("PTS"), get_num("REB"), get_num("AST")
                stl, blk, tov, pm = get_num("STL"), get_num("BLK"), get_num("TO"), get_num("+/-")

                players.append({
                    "name": ath["athlete"]["displayName"],
                    "team": abbr,
                    "win": tinfo.get("win", False),
                    "matchup": f"{abbr} {tinfo.get('score')}-{tinfo.get('oppScore')} {tinfo.get('opp')}",
                    "pts": pts, "reb": reb, "ast": ast, "stl": stl, "blk": blk, "tov": tov, "pm": pm,
                    "fgm": fgm, "fga": fga, "missed": fga - fgm,
                    "fgPct": round(fgm / fga * 100) if fga > 0 else 0,
                    "tpm": tpm, "tpa": tpa,
                    "gameScore": pts + 0.7 * reb + 0.7 * ast + stl + blk - 0.5 * tov
                })

    result = {
        "date": f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}",
        "brick": sorted([p for p in players if p["fga"] >= 10], key=lambda x: (-x["missed"], x["fgPct"], x["pm"]))[:3],
        "empty": sorted([p for p in players if not p["win"]], key=lambda x: -(x["pts"] + 0.5*x["reb"] + 0.5*x["ast"]))[:3],
        "mvp": sorted([p for p in players if p["win"]], key=lambda x: -x["gameScore"])[:3],
    }

    with open("nba_daily.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"已產出 nba_daily.json（解析 {len(events)} 場比賽、{len(players)} 名球員）")

if __name__ == "__main__":
    main()