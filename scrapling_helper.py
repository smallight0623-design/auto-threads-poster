"""
Scrapling 強化網頁擷取模組 (Pillar: Anti-Bot Adaptive Fetcher)
利用 Scrapling 的 TLS 指紋偽裝與自適應 HTML 解析能力，
穩定抓取公告頁面與外部情報，轉為乾淨結構化文字供變動監控與 AI 摘要使用。
"""

import re
from typing import Dict, List

import requests


def fetch_clean_page_snapshot(url: str, max_chars: int = 4000) -> Dict[str, str]:
    """
    優先透過 Scrapling Fetcher（模擬真實瀏覽器 TLS 指紋）抓取頁面，
    回傳 {"ok": bool, "title": str, "text": str, "links": list, "engine": str}。
    若失敗則平滑退回 requests。
    """
    target_url = (url or "").strip()
    if not target_url:
        return {"ok": False, "title": "", "text": "", "links": [], "engine": "none"}

    # 1. 優先嘗試 Scrapling (curl_cffi Chrome TLS 偽裝 + Scrapling Selector 自適應解析)
    try:
        from scrapling import Selector
        page = None
        engine_label = "scrapling"
        try:
            from scrapling.fetchers import Fetcher
            page = Fetcher.get(target_url, impersonate="chrome", timeout=18)
            status = getattr(page, "status", 200)
        except Exception:
            from curl_cffi import requests as c_req
            resp = c_req.get(target_url, impersonate="chrome", timeout=18)
            status = resp.status_code
            if status < 400:
                page = Selector(resp.text, url=resp.url)
                engine_label = "scrapling+curl_cffi"

        if page is not None and int(status) < 400:
            title = (page.css("title::text").get() or "").strip()
            blocks = []
            for sel in ("h1::text", "h2::text", "h3::text", "a::text", "p::text", "li::text"):
                for txt in page.css(sel).getall():
                    cleaned = re.sub(r"\s+", " ", str(txt or "")).strip()
                    if len(cleaned) >= 4 and cleaned not in blocks:
                        blocks.append(cleaned)
            combined = "\n".join(blocks)[:max_chars]
            if not combined and hasattr(page, "get_all_text"):
                combined = re.sub(r"\s+", " ", str(page.get_all_text(ignore_tags=("script", "style", "svg")))).strip()[:max_chars]

            links = []
            for a in page.css("a"):
                href = a.attrib.get("href", "") if hasattr(a, "attrib") else ""
                atxt = re.sub(r"\s+", " ", str(a.text or "")).strip()
                if href and atxt and len(atxt) >= 4:
                    links.append({"text": atxt[:80], "href": href})
                if len(links) >= 15:
                    break

            return {
                "ok": bool(combined),
                "title": title,
                "text": combined,
                "links": links,
                "engine": engine_label,
            }
    except Exception:
        pass

    # 2. Requests fallback
    try:
        resp = requests.get(
            target_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
                "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            },
            timeout=15,
        )
        resp.raise_for_status()
        raw_html = resp.text
        t_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
        title = re.sub(r"<[^>]+>", "", t_m.group(1)).strip() if t_m else ""
        cleaned_html = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
        plain = re.sub(r"<[^>]+>", "\n", cleaned_html)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in plain.splitlines()]
        lines = [ln for ln in lines if len(ln) >= 4]
        return {
            "ok": bool(lines),
            "title": title,
            "text": "\n".join(lines)[:max_chars],
            "links": [],
            "engine": "requests",
        }
    except Exception as e:
        return {"ok": False, "title": "", "text": str(e), "links": [], "engine": "error"}
