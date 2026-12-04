"""
Live Web Search Helper for Threads Patrol & Replies
免額外付費 API Key 的即時聯網搜尋模組（支援 Bing RSS + DuckDuckGo Lite 雙備援），
讓回覆提問、版本情報、活動時間或配裝問題時能取得最新網際網路資料。
"""

import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import List, Dict

import requests


_SEARCH_TRIGGER_KEYWORDS = [
    "?", "？", "嗎", "什麼時候", "幾點", "怎麼", "如何", "哪裡", "哪里", "誰知道",
    "請問", "求解", "想問", "推薦", "配裝", "弱點", "技能", "護石", "珠子",
    "更新", "改版", "活動", "發售", "上線", "幾號", "掉落", "機率", "bug",
    "閃退", "卡頓", "打不過", "怎麼打", "build", "patch", "update", "dlc", "release"
]


def should_search_web(post_text: str) -> bool:
    """判斷該貼文是否包含需要聯網查詢最新資料的提問或情報關鍵字"""
    text = (post_text or "").strip().lower()
    if len(text) < 4:
        return False
    return any(kw in text for kw in _SEARCH_TRIGGER_KEYWORDS)


def build_search_query(post_text: str, game_name: str = "") -> str:
    """從玩家貼文精煉出適合搜尋引擎的查詢字串"""
    cleaned = re.sub(r"https?://\S+", " ", post_text or "")
    cleaned = re.sub(r"[@#]\S+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    snippet = cleaned[:65]
    if game_name and game_name.lower() not in snippet.lower():
        return f"{game_name} {snippet}".strip()
    return snippet


def _search_bing_rss(query: str, max_results: int = 4) -> List[Dict[str, str]]:
    """使用 Bing Search RSS 取得即時搜尋摘要"""
    url = f"https://www.bing.com/search?q={urllib.parse.quote(query)}&format=rss&setlang=zh-Hant"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    }
    resp = requests.get(url, headers=headers, timeout=10)
    resp.raise_for_status()

    root = ET.fromstring(resp.text)
    results = []
    for item in root.findall("./channel/item"):
        title = html.unescape((item.findtext("title") or "").strip())
        desc = html.unescape(re.sub(r"<[^>]+>", "", (item.findtext("description") or "").strip()))
        link = (item.findtext("link") or "").strip()
        if title or desc:
            results.append({"title": title, "snippet": desc[:220], "url": link})
        if len(results) >= max_results:
            break
    return results


def _search_duckduckgo_lite(query: str, max_results: int = 4) -> List[Dict[str, str]]:
    """備援：使用 DuckDuckGo Lite POST 取得即時網頁摘要"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Referer": "https://lite.duckduckgo.com/",
    }
    resp = requests.post("https://lite.duckduckgo.com/lite/", data={"q": query}, headers=headers, timeout=10)
    resp.raise_for_status()
    page_html = resp.text

    titles = re.findall(r'<a[^>]+class="result-link"[^>]*>(.*?)</a>', page_html, re.DOTALL)
    snippets = re.findall(r'<td[^>]+class="result-snippet"[^>]*>(.*?)</td>', page_html, re.DOTALL)

    results = []
    for idx in range(min(len(titles), max_results)):
        t = html.unescape(re.sub(r"<[^>]+>", "", titles[idx])).strip()
        s = html.unescape(re.sub(r"<[^>]+>", "", snippets[idx])).strip() if idx < len(snippets) else ""
        if t or s:
            results.append({"title": t, "snippet": s[:220], "url": ""})
    return results


def search_web_context(query: str, max_results: int = 4) -> str:
    """
    執行即時聯網搜尋並格式化為簡明參考資料文字，供 AI 生成準確回覆使用。
    若所有搜尋來源皆失敗則回傳空字串，不中斷主流程。
    """
    clean_query = (query or "").strip()
    if not clean_query:
        return ""

    results: List[Dict[str, str]] = []
    for fetcher in (_search_bing_rss, _search_duckduckgo_lite):
        try:
            results = fetcher(clean_query, max_results=max_results)
            if results:
                break
        except Exception:
            continue

    if not results:
        return ""

    lines = []
    for i, item in enumerate(results[:max_results], 1):
        title = item.get("title", "")
        snippet = item.get("snippet", "")
        lines.append(f"{i}. {title} — {snippet}".strip(" —"))
    return "\n".join(lines)
