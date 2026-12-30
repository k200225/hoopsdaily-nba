import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TW_TZ = timezone(timedelta(hours=8))


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_gemini_json(prompt):
    """呼叫 Gemini 3.5 Flash-Lite 並要求回傳純 JSON，失敗時回傳 None"""
    if not GEMINI_API_KEY:
        print("⚠️ 未偵測到 GEMINI_API_KEY，略過 AI 翻譯與整理。")
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
        },
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            text = res["candidates"][0]["content"]["parts"][0]["text"]
            text = re.sub(r"^```json\s*|\s*```$", "", text.strip())
            return json.loads(text)
    except Exception as e:
        print(f"Gemini API 呼叫略過/失敗: {e}")
        return None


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


def fetch_tomorrow_schedule(us_date_obj):
    next_day = (us_date_obj + timedelta(days=1)).strftime("%Y%m%d")
    try:
        sb = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={next_day}")
    except Exception:
        return {"date": "", "games": []}

    schedule = []
    for ev in sb.get("events", []):
        comp = ev.get("competitions", [{}])[0]
        competitors = comp.get("competitors", [])
        if len(competitors) < 2:
            continue
        away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[0])
        home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[1])

        iso_date = ev.get("date", "")
        tw_time = "待定"
        if iso_date:
            try:
                dt_utc = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
                dt_tw = dt_utc.astimezone(TW_TZ)
                tw_time = dt_tw.strftime("%m/%d %H:%M")
            except Exception:
                pass

        schedule.append({
            "twTime": tw_time,
            "away": away["team"]["abbreviation"],
            "awayRecord": away.get("records", [{}])[0].get("summary", ""),
            "home": home["team"]["abbreviation"],
            "homeRecord": home.get("records", [{}])[0].get("summary", ""),
        })
    return {
        "date": f"{next_day[:4]}-{next_day[4:6]}-{next_day[6:]}",
        "games": schedule,
    }


def fetch_and_curate_news():
    try:
        data = fetch_json("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/news?limit=15")
    except Exception:
        return []

    raw_articles = []
    for i, a in enumerate(data.get("articles", [])[:12]):
        raw_articles.append({
            "idx": i,
            "headline": a.get("headline", ""),
            "description": a.get("description", ""),
            "url": a.get("links", {}).get("web", {}).get("href", ""),
        })

    if not raw_articles:
        return []

    prompt = f"""你是台灣 NBA 社群小編。請從以下英文 NBA 新聞中，過濾掉無聊的例行官腔，挑出 4 則最有話題性、有趣或關鍵的消息（交易流言、大咖傷病、球星趣聞、衝突或重要里程碑）。
請回傳 JSON 陣列，每筆格式為：
{{"idx": 對應新聞的idx數字, "tag": "交易/傷病/趣聞/焦點", "title": "18字內吸睛繁中標題", "summary": "45字內繁中重點說明"}}

新聞列表：
{json.dumps([{k: v for k, v in a.items() if k != "url"} for a in raw_articles], ensure_ascii=False)}"""

    ai_news = call_gemini_json(prompt)
    if isinstance(ai_news, list) and ai_news:
        for n in ai_news:
            src = next((a for a in raw_articles if a["idx"] == n.get("idx")), None)
            n["url"] = src["url"] if src else ""
        return ai_news[:5]

    return [
        {"tag": "外電", "title": a["headline"][:40], "summary": a["description"][:80], "url": a["url"]}
        for a in raw_articles[:4]
    ]


def fetch_injuries_with_tracker(today_tw_str, played_today_names):
    tracker_path = "injury_tracker.json"
    tracker = {}
    if os.path.exists(tracker_path):
        try:
            with open(tracker_path, "r", encoding="utf-8") as f:
                tracker = json.load(f)
        except Exception:
            tracker = {}

    try:
        data = fetch_json("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries")
    except Exception:
        return {}

    today_dt = datetime.strptime(today_tw_str, "%Y-%m-%d")
    new_tracker = {}
    by_team = {}
    flat_for_ai = []
    played_lower = {name.strip().lower() for name in played_today_names}

    for team_block in data.get("injuries", []):
        team_name = team_block.get("displayName", "")
        inj_list = team_block.get("injuries", [])
        if not inj_list:
            continue

        abbr = ""
        team_items = []
        for inj in inj_list:
            ath = inj.get("athlete", {})
            if not abbr:
                abbr = ath.get("team", {}).get("abbreviation", "") or team_name[:3].upper()

            p_name = ath.get("displayName", "")
            # 防呆：如果該球員今天其實有上場打球，直接過濾掉（避免 ESPN 傷兵表延遲更新）
            if p_name.strip().lower() in played_lower:
                continue

            pid = str(ath.get("id", p_name))
            first_seen = tracker.get(pid, today_tw_str)
            new_tracker[pid] = first_seen
            try:
                days_out = (today_dt - datetime.strptime(first_seen, "%Y-%m-%d")).days + 1
            except Exception:
                days_out = 1

            status = inj.get("status", "Out")
            details = inj.get("details", {}) or {}
            detail_type = details.get("type", "")
            return_date = details.get("returnDate", "")
            short_comment = (inj.get("shortComment", "") or inj.get("longComment", "")).strip()

            # 組合完整備註給 AI 參考，避免空字串讓 AI 亂猜
            combined_note = short_comment
            if not combined_note and detail_type:
                combined_note = f"{detail_type} (return: {return_date})" if return_date else detail_type

            item = {
                "id": pid,
                "name": p_name,
                "status": status,
                "daysOut": days_out,
                "note": combined_note[:140],
                "injury": "",
                "timeline": "",
                "starScore": 0,
            }
            team_items.append(item)
            flat_for_ai.append({"id": pid, "name": p_name, "status": status, "note": item["note"]})

        if abbr and team_items:
            by_team[abbr] = team_items

    with open(tracker_path, "w", encoding="utf-8") as f:
        json.dump(new_tracker, f, ensure_ascii=False, indent=2)

    if flat_for_ai and GEMINI_API_KEY:
        prompt = f"""你是台灣 NBA 數據編輯。請幫以下傷兵名單整理成極簡繁中資訊：
1. "star": 球星等級 1~10（巨星 9~10，主力 6~8，替補 1~5）
2. "zhStatus": 簡短中文狀態（缺陣 / 每日觀察 / 賽季報銷）
3. "injury": 10字內傷病部位與原因（例如：左腳阿基里斯腱發炎；若 note 完全沒有傷勢資訊請填「待球團更新」，勿編造）
4. "timeline": 12字內預估缺陣或復出時間（例如：10–14 天後重評、預計一月初復出；若 note 完全沒提時間請填「待評估」）

請回傳 JSON 物件，key 為球員 "id"，value 為 {{"star": int, "zhStatus": str, "injury": str, "timeline": str}}。
名單：
{json.dumps(flat_for_ai[:90], ensure_ascii=False)}"""
        ai_map = call_gemini_json(prompt)
        if isinstance(ai_map, dict):
            for abbr, items in by_team.items():
                for it in items:
                    info = ai_map.get(it["id"])
                    if info:
                        it["starScore"] = int(info.get("star", 0))
                        it["status"] = info.get("zhStatus", it["status"])
                        it["injury"] = info.get("injury", "")
                        it["timeline"] = info.get("timeline", "")
                items.sort(key=lambda x: (-x["starScore"], -x["daysOut"]))

    return by_team


def main():
    if len(sys.argv) > 1:
        date_str = sys.argv[1]
        us_date_obj = datetime.strptime(date_str, "%Y%m%d")
    else:
        us_date_obj = datetime.now(timezone.utc) - timedelta(hours=16)
        date_str = us_date_obj.strftime("%Y%m%d")

    today_tw_str = datetime.now(TW_TZ).strftime("%Y-%m-%d")

    sb = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={date_str}")
    events = [e for e in sb.get("events", []) if e.get("status", {}).get("type", {}).get("completed")]

    players = []
    games = []
    recap_texts = []

    for ev in events:
        summary = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={ev['id']}")
        comp = summary.get("header", {}).get("competitions", [{}])[0]
        competitors = comp.get("competitors", [])
        if len(competitors) < 2:
            continue

        article = summary.get("article", {})
        if article.get("headline") or article.get("story"):
            clean_story = re.sub(r"<[^>]+>", " ", article.get("story", ""))
            recap_texts.append(f"【{article.get('headline', '')}】{clean_story[:900]}")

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

    ai_records = []
    if recap_texts and GEMINI_API_KEY:
        recap_prompt = f"""你是台灣 NBA 數據編輯。請閱讀以下今日比賽賽後報導，專門挑出「破紀錄、歷史里程碑、隊史紀錄、生涯新高」的具體事實（如果沒有就回傳空陣列 []）。
請回傳 JSON 陣列，每筆格式：{{"player": "球員英文名", "team": "球隊縮寫如LAL", "record": "30字內繁中紀錄描述"}}。

賽後報導：
{chr(10).join(recap_texts)}"""
        res_rec = call_gemini_json(recap_prompt)
        if isinstance(res_rec, list):
            ai_records = res_rec[:4]

    brick_pool = [p for p in players if p["fga"] >= 10 and p["fgPct"] <= 38 and p["pts"] < 25]
    if len(brick_pool) < 3:
        brick_pool = [p for p in players if p["fga"] >= 10 and p["fgPct"] <= 42]

    records = [p for p in players if p["recordTags"]]
    records.sort(key=lambda x: (-len(x["recordTags"]), -x["gameScore"]))

    played_today_names = {p["name"] for p in players}

    result = {
        "date": f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:]}",
        "updatedAtTW": datetime.now(TW_TZ).strftime("%Y-%m-%d %H:%M"),
        "games": games,
        "brick": sorted(brick_pool, key=lambda x: (-x["missed"], x["fgPct"], x["pm"]))[:3],
        "empty": sorted([p for p in players if not p["win"]], key=lambda x: -(x["pts"] + 0.5*x["reb"] + 0.5*x["ast"]))[:3],
        "mvp": sorted([p for p in players if p["win"]], key=lambda x: -x["gameScore"])[:3],
        "records": records[:5],
        "aiRecords": ai_records,
        "news": fetch_and_curate_news(),
        "tomorrow": fetch_tomorrow_schedule(us_date_obj),
        "injuries": fetch_injuries_with_tracker(today_tw_str, played_today_names),
    }

    with open("nba_daily.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    try:
        from generate_ai_content import enrich_file
        enrich_file("nba_daily.json")
    except Exception as exc:
        print(f"[V3.1] AI 文案模組未執行，保留 V2 資料：{exc}")
    print(f"V2/V3.1 更新完成：{len(games)} 場比賽、{len(ai_records)} 筆 AI 紀錄、{len(result['news'])} 則新聞、{len(result['injuries'])} 隊傷兵")


if __name__ == "__main__":
    main()
