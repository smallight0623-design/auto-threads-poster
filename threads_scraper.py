import sys
import urllib.parse
import asyncio
from playwright.async_api import async_playwright

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

async def _extract_threads_posts_from_page(page, min_likes: int, required_handle: str = "") -> list:
    """從已開啟的 Threads 頁面擷取貼文、讚數與媒體資訊"""
    raw_posts = await page.eval_on_selector_all(
        "div[data-pressable-container='true']",
        """containers => containers.map((c, idx) => {
            const link = c.querySelector('a[href*="/post/"]') || c.querySelector('a[href*="/@"]');
            const permalink = link ? link.href : '';
            const authorMatch = permalink.match(/\\/@([^\\/]+)/);
            const authorHandle = authorMatch ? authorMatch[1] : '';

            const textNodes = c.querySelectorAll('span[dir="auto"]');
            let rawLines = Array.from(textNodes)
                .map(s => (s.innerText || '').replace(/\\u00a0/g, ' ').trim())
                .filter(Boolean);
            let contentLines = rawLines.filter(line => {
                if (!line || line.length <= 1) return false;
                if (authorHandle && line.toLowerCase() === authorHandle.toLowerCase()) return false;
                if (/^(\\d+(\\.\\d+)?[kKmM]?|\\d+[smhdw]|\\d+(?:分鐘|小時|天|週)|\\/|Translate|翻譯年糕|翻譯|更多)$/i.test(line)) return false;
                if (line.includes('•')) return false;
                return true;
            });

            const img = c.querySelector('img[src*="cdninstagram"], img[src*="fbcdn"]');
            const video = c.querySelector('video[src]');
            let mediaType = 'TEXT';
            let mediaUrl = null;
            if (video && video.src) {
                mediaType = 'VIDEO';
                mediaUrl = video.src;
            } else if (img && img.src && !img.src.includes('profile')) {
                mediaType = 'IMAGE';
                mediaUrl = img.src;
            }

            const buttons = c.querySelectorAll('div[role="button"]');
            let likes = 0;
            for (const b of buttons) {
                const txt = b.innerText.trim();
                if (/^\\d+(\\.\\d+)?[kKmM]?$/.test(txt)) {
                    let multiplier = 1;
                    if (txt.toLowerCase().includes('k')) multiplier = 1000;
                    if (txt.toLowerCase().includes('m')) multiplier = 1000000;
                    likes = Math.round(parseFloat(txt) * multiplier);
                    break;
                }
            }

            return {
                id: permalink ? ('th_' + permalink.split('/').filter(Boolean).pop()) : ('th_post_' + idx),
                content: contentLines.join('\\n'),
                mediaType,
                mediaUrl,
                likes,
                permalink,
                authorHandle
            };
        })"""
    )

    posts = []
    req_clean = required_handle.lstrip("@").strip().lower()
    for p in raw_posts:
        if not p.get("content"):
            continue
        if p.get("likes", 0) < min_likes:
            continue
        author = (p.get("authorHandle") or "").strip()
        if req_clean and author and author.lower() != req_clean:
            continue

        posts.append({
            "id": p["id"],
            "title": p["content"].split("\n")[0][:60],
            "full_content": p["content"],
            "upvotes": p["likes"],
            "media_type": p["mediaType"],
            "media_url": p["mediaUrl"],
            "permalink": p["permalink"],
            "author_handle": f"@{author or req_clean}" if (author or req_clean) else "",
            "is_curated_source": bool(req_clean),
            "source_platform": "Threads"
        })
    return posts


async def fetch_top_threads_posts(query: str, min_likes: int = 50, session_file: str = "threads_session.json", sort_recent: bool = False):
    """
    透過 Playwright 採集 Threads 上的熱門/即時貼文。
    可做為 Facebook 帳號發文或 Threads 7 天冷卻爆文Vault的外部來源。
    """
    encoded_query = urllib.parse.quote(query)
    filter_param = "&serp_type=recent" if sort_recent else ""
    url = f"https://www.threads.net/search?q={encoded_query}{filter_param}"

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
        )
        context_kwargs = {
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
            "viewport": {"width": 1920, "height": 1080}
        }
        import os
        if session_file and os.path.exists(session_file):
            context_kwargs["storage_state"] = session_file

        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()
        await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(3500)
        except Exception as e:
            await browser.close()
            raise Exception(f"無法載入 Threads 搜尋頁面: {str(e)}")

        posts = await _extract_threads_posts_from_page(page, min_likes=min_likes)
        await browser.close()
        return posts


async def fetch_threads_user_posts(handles: list, min_likes: int = 30, session_file: str = "threads_session.json", limit_per_handle: int = 5) -> list:
    """
    只從使用者指定的 Threads 主流/頭部帳號主頁 (@handle) 採集貼文與圖片/影片。
    """
    clean_handles = [h.lstrip("@").strip() for h in (handles or []) if h and str(h).strip()]
    if not clean_handles:
        return []

    import os
    all_posts = []
    seen_ids = set()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
        )
        context_kwargs = {
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
            "viewport": {"width": 1920, "height": 1080}
        }
        if session_file and os.path.exists(session_file):
            context_kwargs["storage_state"] = session_file

        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()
        await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

        try:
            for handle in clean_handles:
                url = f"https://www.threads.net/@{handle}"
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                    await page.wait_for_timeout(3000)
                    await page.mouse.wheel(0, 800)
                    await page.wait_for_timeout(1500)
                    posts = await _extract_threads_posts_from_page(page, min_likes=min_likes, required_handle=handle)
                    count_added = 0
                    for item in posts:
                        if item["id"] not in seen_ids:
                            seen_ids.add(item["id"])
                            all_posts.append(item)
                            count_added += 1
                        if count_added >= limit_per_handle:
                            break
                    print(f"✅ [Threads Curated] @{handle} 採集 {count_added} 篇達標貼文 (≥{min_likes} 讚)")
                except Exception as he:
                    print(f"⚠️ [Threads Curated] @{handle} 抓取跳過: {he}")
        finally:
            await browser.close()

    return all_posts
