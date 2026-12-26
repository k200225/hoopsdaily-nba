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

def detect_records(p):
    tags = []
    if p["pts"] >= 50:
        tags.append(f"單場狂轟 {p['pts']} 分（50+ 俱樂部）")
    elif p["pts"] >= 40 and p["reb"] >= 10:
        tags.append(f"單場 {p['pts']} 分 {p['reb']} 籃板（40+10 怪物數據）")
    elif p["pts"] >= 40:
        tags.append(f"單場轟下 {p['pts']} 分")

    dd_cats = sum(1 for x in [p["pts"], p["reb"], p["ast"], p["stl"], p["blk"]] if x >= 10)
    if dd_cats >= 3:
        tags.append(f"大三元達成（{p['pts']}分 {p['reb']}板 {p['ast']}助）")

    if p["fta"] >= 20:
        tags.append(f"單場買到 {p['fta']} 次罰球（命中 {p['ftm']} 球）")
    if p["tpm"] >= 8:
        tags.append(f"單場飆進 {p['tpm']} 記三分球")
    if p["reb"] >= 20:
        tags.append(f"單場狂抓 {p['reb']} 顆籃板")
    if p["ast"] >= 15:
        tags.append(f"單場送出 {p['ast']} 次助攻")
    if p["blk"] >= 6:
        tags.append(f"單場賞出 {p['blk']} 記麻辣鍋")
    if p["stl"] >= 6:
        tags.append(f"單場抄截 {p['stl']} 次")
    if p["ast"] >= 10 and p["tov"] == 0:
        tags.append(f"{p['ast']} 助攻 0 失誤完美控場")
    return tags

def main():
    if len(sys.argv) > 1:
        date_str = sys.argv[1]
    else:
        us_now = datetime.now(timezone.utc) - timedelta(hours=16)
        date_str = us_now.strftime("%Y%m%d")

    sb = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={date_str}")
    events = [e for e in sb.get("events", []) if e.get("status", {}).get("type", {}).get("completed")]

    players = []
    games = []

    for ev in events:
        summary = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={ev['id']}")
        comp = summary.get("header", {}).get("competitions", [{}])[0]
        competitors = comp.get("competitors", [])
        if len(competitors) < 2:
            continue

        away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[0])
        home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[1])

        teams_map = {
            away["team"]["abbreviation"]: {
                "win": bool(away.get("winner")),
                "score": away.get("score", "0"),
                "opp": home["team"]["abbreviation"],
                "oppScore": home.get("score", "0"),
            },
            home["team"]["abbreviation"]: {
                "win": bool(home.get("winner")),
                "score": home.get("score", "0"),
                "opp": away["team"]["abbreviation"],
                "oppScore": away.get("score", "0"),
            },
        }

        game_players = []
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
                ftm, fta = parse_ma(s[idx("FT")] if idx("FT") >= 0 else "0-0")
                pts, reb, ast = get_num("PTS"), get_num("REB"), get_num("AST")
                stl, blk, tov, pm = get_num("STL"), get_num("BLK"), get_num("TO"), get_num("+/-")

                p_obj = {
                    "name": ath["athlete"]["displayName"],
                    "team": abbr,
                    "win": tinfo.get("win", False),
                    "matchup": f"{abbr} {tinfo.get('score')}-{tinfo.get('oppScore')} {tinfo.get('opp')}",
                    "pts": pts, "reb": reb, "ast": ast, "stl": stl, "blk": blk, "tov": tov, "pm": pm,
                    "fgm": fgm, "fga": fga, "missed": fga - fgm,
                    "fgPct": round(fgm / fga * 100) if fga > 0 else 0,
                    "tpm": tpm, "tpa": tpa, "ftm": ftm, "fta": fta,
                    "gameScore": pts + 0.7 * reb + 0.7 * ast + stl + blk - 0.5 * tov
                }
                p_obj["recordTags"] = detect_records(p_obj)
                players.append(p_obj)
                game_players.append(p_obj)

        top_p = max(game_players, key=lambda x: x["gameScore"]) if game_players else None
        games.append({
            "away": away["team"]["abbreviation"],
            "awayScore": int(away.get("score", 0)),
            "awayWin": bool(away.get("winner")),
            "home": home["team"]["abbreviation"],
            "homeScore": int(home.get("score", 0)),
            "homeWin": bool(home.get("winner")),
            "topPlayer": f"{top_p['name']} ({top_p['pts']}分 {top_p['reb']}板 {top_p['ast']}助)" if top_p else ""
        })

    # 1. 打鐵戰犯：出手>=10、命中率<=38%、得分<25（避免誤傷高分球星）
    brick_pool = [p for p in players if p["fga"] >= 10 and p["fgPct"] <= 38 and p["pts"] < 25]
    if len(brick_pool) < 3:
        brick_pool = [p for p in players if p["fga"] >= 10 and p["fgPct"] <= 42]

    # 2. 紀錄雷達：有觸發特殊紀錄標籤的球員
    records = [p for p in players if p["recordTags"]]
    records.sort(key=lambda x: (-len(x["recordTags"]), -x["gameScore"]))

    result = {
        "date": f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}",
        "games": games,
        "brick": sorted(brick_pool, key=lambda x: (-x["missed"], x["fgPct"], x["pm"]))[:3],
        "empty": sorted([p for p in players if not p["win"]], key=lambda x: -(x["pts"] + 0.5*x["reb"] + 0.5*x["ast"]))[:3],
        "mvp": sorted([p for p in players if p["win"]], key=lambda x: -x["gameScore"])[:3],
        "records": records[:5],
    }

    with open("nba_daily.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"已產出 nba_daily.json（{len(games)} 場比賽、{len(players)} 名球員、{len(records)} 筆紀錄）")

if __name__ == "__main__":
    main()
