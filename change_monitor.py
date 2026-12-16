"""
24H 官網與競品變動監控模組 (借鑑 Changedetection.io)
自動定期比對指定網站（如傳說對決官方公告、巴哈精華、競品賣場）內容是否出現新增/改動，
偵測到變化時呼叫 AI 提煉差異重點，立即推送 Discord 通知並提供總部與 Threads 優先素材來源。
"""

import datetime
import difflib
import hashlib
import json
import os
from typing import Any, Dict, List

import account_manager
import ai_engine
import proxy_browser
import scrapling_helper

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
WATCHLIST_FILE = os.path.join(DATA_DIR, "change_watchlist.json")
STATE_FILE = os.path.join(DATA_DIR, "change_monitor_state.json")

DEFAULT_WATCHLIST = [
    {
        "id": "aov_garena_news",
        "name": "Garena 傳說對決官方公告",
        "url": "https://moba.garena.tw/news",
        "enabled": True,
    },
    {
        "id": "baha_aov_board",
        "name": "巴哈姆特《傳說對決》哈啦板首頁",
        "url": "https://forum.gamer.com.tw/B.php?bsn=30518",
        "enabled": True,
    },
]


def _ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def load_watchlist() -> List[Dict[str, Any]]:
    _ensure_data_dir()
    if os.path.exists(WATCHLIST_FILE):
        try:
            with open(WATCHLIST_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and data:
                    return data
        except Exception:
            pass
    save_watchlist(DEFAULT_WATCHLIST)
    return list(DEFAULT_WATCHLIST)


def save_watchlist(items: List[Dict[str, Any]]):
    _ensure_data_dir()
    with open(WATCHLIST_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)


def load_monitor_state() -> Dict[str, Any]:
    _ensure_data_dir()
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}


def save_monitor_state(state: Dict[str, Any]):
    _ensure_data_dir()
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def _summarize_diff_with_ai(name: str, url: str, added_lines: List[str], config: dict) -> str:
    joined = "\n".join(added_lines[:20])[:1400]
    prompt = f"""
你是一位遊戲營運監控助手。以下監控目標剛剛發生內容更新：
- 監控項目：{name}
- 網址：{url}
- 新出現的文字重點：
\"\"\"{joined}\"\"\"

請用繁體中文條列 2~3 個具體更新重點（例如新活動、新造型、版本改動或新討論），總字數控制在 120 字內，語氣精簡清晰。
"""
    res = ai_engine._post_chat_with_retry([{"role": "user", "content": prompt}], config or {}, temperature=0.3, timeout=25)
    return res.strip() if res else joined[:180]


def run_change_monitor_check(notify_discord: bool = True) -> Dict[str, Any]:
    """
    掃描所有啟用中的監控網址，比對頁面指紋與新增內容。
    回傳檢查報告 {"checked": int, "changes": list, "state": dict}
    """
    watchlist = load_watchlist()
    state = load_monitor_state()
    gcfg = account_manager.get_global_settings()
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    checked = 0
    changes = []

    for target in watchlist:
        if not target.get("enabled", True):
            continue
        tid = target.get("id") or hashlib.md5(target.get("url", "").encode("utf-8")).hexdigest()[:8]
        tname = target.get("name", tid)
        turl = target.get("url", "").strip()
        if not turl:
            continue

        snap = scrapling_helper.fetch_clean_page_snapshot(turl, max_chars=3500)
        checked += 1
        if not snap.get("ok"):
            prev = state.get(tid, {})
            prev.update({"name": tname, "url": turl, "last_checked": now_str, "last_status": "FETCH_FAILED", "engine": snap.get("engine")})
            state[tid] = prev
            continue

        new_text = snap["text"]
        new_lines = [ln.strip() for ln in new_text.splitlines() if ln.strip()][:80]
        norm_text = "\n".join(new_lines)
        new_hash = hashlib.sha256(norm_text.encode("utf-8")).hexdigest()[:16]

        prev = state.get(tid) or {}
        old_hash = prev.get("hash", "")
        old_lines = prev.get("lines", [])

        status_label = "UNCHANGED"
        summary_text = prev.get("last_summary", "")

        if not old_hash:
            status_label = "INITIALIZED"
            summary_text = f"已完成初次基準快照（共擷取 {len(new_lines)} 行重點）。"
        elif new_hash != old_hash:
            diff_added = [
                line[2:]
                for line in difflib.ndiff(old_lines, new_lines)
                if line.startswith("+ ") and len(line[2:].strip()) >= 6
            ]
            if len(diff_added) >= 1:
                status_label = "CHANGED"
                summary_text = _summarize_diff_with_ai(tname, turl, diff_added, gcfg)
                changes.append({
                    "id": tid,
                    "name": tname,
                    "url": turl,
                    "summary": summary_text,
                    "added_sample": diff_added[:6],
                    "detected_at": now_str,
                })
                if notify_discord:
                    proxy_browser.send_discord_alert(
                        f"📡 變動監控通知｜{tname}",
                        f"網址：{turl}\n\n**AI 摘要重點**：\n{summary_text}",
                        color=0x5865F2,
                        footer_text="Changedetection 輕量監控雷達",
                    )

        state[tid] = {
            "id": tid,
            "name": tname,
            "url": turl,
            "hash": new_hash,
            "lines": new_lines,
            "engine": snap.get("engine"),
            "last_checked": now_str,
            "last_status": status_label,
            "last_summary": summary_text,
            "changed_at": now_str if status_label == "CHANGED" else prev.get("changed_at", ""),
        }

    save_monitor_state(state)
    return {"checked": checked, "changes": changes, "state": state}
