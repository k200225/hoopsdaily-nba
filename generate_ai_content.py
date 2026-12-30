#!/usr/bin/env python3
"""HoopsDaily V3.1: enrich nba_daily.json with AI captions and topic scores.
Runs server-side in GitHub Actions. Never expose GEMINI_API_KEY to the browser.
"""
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
API_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={API_KEY}"


def compact_player(p):
    keys = ("name", "team", "pts", "reb", "ast", "stl", "blk", "tov", "pm", "fgm", "fga", "fgPct", "missed", "tpm", "tpa", "win", "matchup", "recordTags")
    return {k: p.get(k) for k in keys if k in p}


def build_context(data):
    context = {
        "date": data.get("date"),
        "games": data.get("games", [])[:12],
        "brick": [compact_player(p) for p in data.get("brick", [])[:3]],
        "empty": [compact_player(p) for p in data.get("empty", [])[:3]],
        "mvp": [compact_player(p) for p in data.get("mvp", [])[:3]],
        "records": [compact_player(p) for p in data.get("records", [])[:5]],
        "aiRecords": data.get("aiRecords", [])[:4],
        "news": data.get("news", [])[:5],
        "tomorrow": data.get("tomorrow", {}),
        "injuries": {},
    }
    # Keep injury payload small and do not infer medical details absent from source.
    for team, players in (data.get("injuries") or {}).items():
        context["injuries"][team] = [
            {k: p.get(k) for k in ("name", "status", "injury", "timeline", "note", "starScore") if k in p}
            for p in players[:4]
        ]
    return context


def fallback_content(data):
    """Safe fallback: UI keeps V2 captions if AI is unavailable."""
    return {"version": 1, "model": MODEL, "generatedAt": None, "tabs": {}}


def call_gemini(context):
    prompt = """你是台灣 NBA Threads 社群編輯，為 HoopsDaily 產生可直接發布的繁體中文貼文。
只根據輸入 JSON 的事實寫作，不得補造球員數據、比賽結果、傷勢、紀錄或新聞細節。
請為有資料的欄目產生 tabs 物件，key 只能使用 recap、brick、empty、mvp、records、news、tomorrow、injuries。
每個欄目包含 score（0-100 整數）、reason（繁中 30 字內）、captions 物件，captions 必須包含 data、fan、debate 三種文案。
文案要求：每篇約 45-100 個中文字；自然台灣球迷口吻；有具體開頭與一個容易回答的問題；不亂下定論、不羞辱球員、不把推測寫成事實；沒有足夠資料的欄目不要輸出。
data=客觀數據型；fan=球迷輕鬆吐槽/共鳴型；debate=有觀點的討論型，但不可刻意造謠或挑釁。
打鐵榜只描述低命中/大量出手，不直接判定球員是輸球主因。空砍欄目須以輸球球員資料為準。傷兵文案只能使用來源已有狀態及傷勢描述，若缺資料就說待更新。
請只回傳合法 JSON，格式：{"tabs":{"brick":{"score":80,"reason":"...","captions":{"data":"...","fan":"...","debate":"..."}}}}。
輸入資料：\n""" + json.dumps(context, ensure_ascii=False)
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.65,
            "maxOutputTokens": 3000,
        },
    }
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
    text = result["candidates"][0]["content"]["parts"][0]["text"].strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    parsed = json.loads(text)
    return parsed.get("tabs", {}) if isinstance(parsed, dict) else {}


def validate_tabs(tabs):
    valid = {}
    allowed = {"recap", "brick", "empty", "mvp", "records", "news", "tomorrow", "injuries"}
    for key, item in (tabs or {}).items():
        if key not in allowed or not isinstance(item, dict):
            continue
        captions = item.get("captions") or {}
        clean = {}
        for style in ("data", "fan", "debate"):
            value = captions.get(style)
            if isinstance(value, str) and value.strip():
                clean[style] = value.strip()[:600]
        if not clean:
            continue
        try:
            score = max(0, min(100, int(item.get("score", 0))))
        except (TypeError, ValueError):
            score = 0
        valid[key] = {
            "score": score,
            "reason": str(item.get("reason", ""))[:80],
            "captions": clean,
        }
    return valid


def enrich_file(path="nba_daily.json"):
    file_path = Path(path)
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not API_KEY:
        print("[V3.1] GEMINI_API_KEY 未設定，保留 V2 文案，不產生 aiContent。")
        data["aiContent"] = fallback_content(data)
    else:
        try:
            tabs = validate_tabs(call_gemini(build_context(data)))
            data["aiContent"] = {
                "version": 1,
                "model": MODEL,
                "generatedAt": data.get("updatedAtTW"),
                "tabs": tabs,
            }
            print(f"[V3.1] AI 文案完成：{len(tabs)} 個欄目。")
        except Exception as exc:
            print(f"[V3.1] Gemini 生成失敗，保留 V2 文案：{exc}")
            data["aiContent"] = fallback_content(data)
    file_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


if __name__ == "__main__":
    enrich_file()
