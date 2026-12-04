import os
import sys
import hashlib
import asyncio

import account_manager
import facebook_playwright

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def _resolve_fb_source_session(session_file: str) -> str:
    """依序檢查指定路徑、環境變數 FACEBOOK_SESSION_DATA 與商務 FB Session 檔案"""
    candidates = [
        session_file,
        os.path.join("accounts", "acc_fb_groups", "facebook_session.json"),
        "facebook_session.json",
    ]
    for cand in candidates:
        if cand and os.path.exists(cand):
            return cand
    return account_manager.materialize_session_file(
        session_file or "facebook_session.json", "FACEBOOK_SESSION_DATA", "facebook_session.json"
    )


async def fetch_top_facebook_posts(target_urls: list, session_file: str = "facebook_session.json", limit: int = 10, min_likes: int = 0) -> list:
    """
    透過 Patchright + 台灣靜態代理載入 Facebook Session，抓取指定社團或粉專的熱門圖文貼文，
    供 Threads 搬運與在地化改寫使用。
    """
    resolved_session = _resolve_fb_source_session(session_file)
    if not resolved_session or not os.path.exists(resolved_session):
        print("ℹ️ [FB 採集器] 尚未設定有效的 Facebook Session，略過 FB 來源抓取。")
        return []

    if not target_urls:
        return []

    posts = []
    seen_hashes = set()

    async_pw, use_pr = facebook_playwright.get_fb_async_playwright()
    async with async_pw() as p:
        browser, _ctx, page = await facebook_playwright.open_fb_browser_context(
            p,
            session_file=resolved_session,
            is_headless=True,
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
            use_patchright=use_pr,
        )

        try:
            for url in target_urls:
                if len(posts) >= limit:
                    break
                try:
                    target_url = url
                    if "/groups/" in target_url and "sorting_setting=" not in target_url:
                        sep = "&" if "?" in target_url else "?"
                        target_url = f"{target_url}{sep}sorting_setting=TOP_POSTS"
                    print(f"📡 [FB 採集器] 正在掃描來源頁面: {target_url}")
                    await page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
                    await asyncio.sleep(3.5)

                    if "login" in page.url or "checkpoint" in page.url:
                        print(f"⚠️ [FB 採集器] Facebook Session 無效或需驗證 ({page.url})，跳過此來源。")
                        break

                    await page.mouse.wheel(0, 1100)
                    await asyncio.sleep(2.2)

                    extracted = await page.evaluate(r'''() => {
                        const results = [];
                        const articles = Array.from(document.querySelectorAll('div[role="article"]'));
                        for (const art of articles) {
                            const msgEl = art.querySelector('div[data-ad-preview="message"], div[dir="auto"]');
                            const rawText = msgEl ? (msgEl.innerText || '').trim() : (art.innerText || '').trim();
                            if (rawText.length < 12) continue;

                            let mediaType = 'TEXT';
                            let mediaUrl = null;
                            const videoEl = art.querySelector('video[src]');
                            const imgEl = art.querySelector('img[src*="scontent"], img[src*="fbcdn"]');
                            if (videoEl && videoEl.src && !videoEl.src.startsWith('blob:')) {
                                mediaType = 'VIDEO';
                                mediaUrl = videoEl.src;
                            } else if (imgEl && imgEl.src && (imgEl.width >= 200 || imgEl.naturalWidth >= 200)) {
                                mediaType = 'IMAGE';
                                mediaUrl = imgEl.src;
                            }

                            // 嘗試解析貼文讚數 / 心情數
                            let likes = 0;
                            const likeSpan = art.querySelector('[aria-label*="心情"], [aria-label*="讚"], span[class]');
                            const artText = art.innerText || '';
                            const mLike = artText.match(/(\d+(?:\.\d+)?)\s*(?:萬|K|k)?\s*(?:個讚|人說讚|心情|Reactions)/);
                            if (mLike) {
                                let num = parseFloat(mLike[1]);
                                if (mLike[0].includes('萬')) num *= 10000;
                                else if (/k/i.test(mLike[0])) num *= 1000;
                                likes = Math.round(num);
                            } else if (likeSpan) {
                                const lbl = likeSpan.getAttribute('aria-label') || '';
                                const lm = lbl.match(/(\d+)/);
                                if (lm) likes = parseInt(lm[1], 10);
                            }

                            const linkEl = art.querySelector('a[href*="/posts/"], a[href*="/permalink/"]');
                            const permalink = linkEl ? linkEl.href.split('?')[0] : '';

                            results.push({
                                text: rawText.slice(0, 1200),
                                mediaType,
                                mediaUrl,
                                likes,
                                permalink
                            });
                            if (results.length >= 10) break;
                        }
                        return results;
                    }''')

                    for item in extracted:
                        txt = item.get("text", "").strip()
                        if not txt:
                            continue
                        est_likes = int(item.get("likes") or (40 if item.get("mediaType") == "IMAGE" else 20))
                        if min_likes and est_likes < min_likes:
                            continue
                        digest = hashlib.md5(txt[:120].encode("utf-8")).hexdigest()[:12]
                        if digest in seen_hashes:
                            continue
                        seen_hashes.add(digest)

                        first_line = txt.splitlines()[0][:60]
                        posts.append({
                            "id": f"fb_{digest}",
                            "title": first_line,
                            "full_content": txt,
                            "upvotes": est_likes,
                            "replies_count": 0,
                            "media_type": item.get("mediaType", "TEXT"),
                            "media_url": item.get("mediaUrl"),
                            "permalink": item.get("permalink") or url,
                            "is_curated_source": True,
                            "author_handle": "FB精選社團",
                            "source_platform": "Facebook"
                        })
                        if len(posts) >= limit:
                            break
                except Exception as ue:
                    print(f"⚠️ [FB 採集器] 掃描 {url} 發生警告: {ue}")
        finally:
            await browser.close()

    print(f"✅ [FB 採集器] 成功採集 {len(posts)} 篇 FB 貼文素材！")
    return posts[:limit]
