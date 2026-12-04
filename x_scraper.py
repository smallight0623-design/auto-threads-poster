import sys
import os
import urllib.parse
import asyncio
from playwright.async_api import async_playwright

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

async def _extract_x_posts_from_page(page, min_likes: int, required_handle: str = "") -> list:
    """從已載入的 X (Twitter) 頁面提取貼文資料並依讚數與帳號白名單過濾 (兼容新版 <article> DOM)"""
    raw_tweets = await page.eval_on_selector_all(
        "article",
        """tweets => tweets.map((t, idx) => {
            const textEl = t.querySelector('[data-testid=\"tweetText\"]');
            let fullText = textEl ? textEl.innerText.trim() : '';
            if (!fullText) {
                const langEls = Array.from(t.querySelectorAll('[lang]'))
                    .map(el => (el.innerText || '').trim())
                    .filter(Boolean);
                if (langEls.length > 0) {
                    fullText = langEls.join('\\n');
                }
            }

            // 連結與 ID (優先取乾淨 /<user>/status/<id> 連結，排除 /analytics /photo 等尾綴)
            const statusLinks = Array.from(t.querySelectorAll('a[href*=\"/status/\"]'))
                .map(a => a.getAttribute('href') || '');
            let cleanHref = '';
            for (const h of statusLinks) {
                const m = h.match(/^(\\/[^\\/]+\\/status\\/\\d+)/i);
                if (m) {
                    cleanHref = m[1];
                    break;
                }
            }
            const permalink = cleanHref ? ('https://x.com' + cleanHref) : '';
            const tweetId = cleanHref ? ('x_' + cleanHref.split('/status/').pop()) : ('x_tweet_' + idx);
            const authorMatch = cleanHref.match(/^\\/([^\\/]+)\\/status\\//i);
            const authorHandle = authorMatch ? authorMatch[1] : '';

            // 媒體檢測 (影片 blob URL 改以推文 permalink 供 yt-dlp 下載實體 mp4)
            const img = t.querySelector('[data-testid=\"tweetPhoto\"] img, img[src*=\"pbs.twimg.com/media\"]');
            const video = t.querySelector('video');
            let mediaType = 'TEXT';
            let mediaUrl = null;

            if (video) {
                const vsrc = video.getAttribute('src') || '';
                mediaType = 'VIDEO';
                mediaUrl = (vsrc && !vsrc.startsWith('blob:')) ? vsrc : (permalink || null);
            } else if (img && img.src) {
                mediaType = 'IMAGE';
                mediaUrl = img.src;
            }

            // 讚數 (兼容 innerText 與 aria-label="12 Likes. Like")
            let likes = 0;
            const likeBtn = t.querySelector('[data-testid=\"like\"], button[aria-label*=\"Like\"], button[aria-label*=\"喜歡\"]');
            if (likeBtn) {
                const txt = (likeBtn.innerText || '').trim();
                const aria = (likeBtn.getAttribute('aria-label') || '').trim();
                const parseCount = (s) => {
                    if (/^\\d+(\\.\\d+)?[kKmM]?$/.test(s)) {
                        let mult = 1;
                        if (s.toLowerCase().includes('k')) mult = 1000;
                        if (s.toLowerCase().includes('m')) mult = 1000000;
                        return Math.round(parseFloat(s) * mult);
                    }
                    const am = s.match(/(\\d+(?:\\.\\d+)?[kKmM]?)\\s*(?:Like|喜歡)/i);
                    if (am) {
                        let mult = 1;
                        if (am[1].toLowerCase().includes('k')) mult = 1000;
                        if (am[1].toLowerCase().includes('m')) mult = 1000000;
                        return Math.round(parseFloat(am[1]) * mult);
                    }
                    return 0;
                };
                likes = parseCount(txt) || parseCount(aria);
            }

            return {
                id: tweetId,
                content: fullText,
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
    for t in raw_tweets:
        if not t.get("content"):
            continue
        if t.get("likes", 0) < min_likes:
            continue
        author = (t.get("authorHandle") or "").strip()
        if req_clean and author.lower() != req_clean:
            continue

        posts.append({
            "id": t["id"],
            "title": t["content"].split("\n")[0][:60],
            "full_content": t["content"],
            "upvotes": t["likes"],
            "media_type": t["mediaType"],
            "media_url": t["mediaUrl"],
            "permalink": t["permalink"],
            "author_handle": f"@{author or req_clean}" if (author or req_clean) else "",
            "is_curated_source": bool(req_clean),
            "source_platform": "X (Twitter)"
        })
    return posts


def _prepare_x_session_file(session_file: str) -> str:
    """解析本地或環境變數 X_SESSION_DATA 的 X Session 檔案路徑"""
    if (not session_file or not os.path.exists(session_file)) and os.getenv("X_SESSION_DATA", "").strip():
        env_x = os.getenv("X_SESSION_DATA", "").strip()
        try:
            import base64, json
            if not env_x.startswith("{"):
                env_x = base64.b64decode(env_x).decode("utf-8")
            json.loads(env_x)
            target_x_path = session_file or "x_session.json"
            os.makedirs(os.path.dirname(os.path.abspath(target_x_path)), exist_ok=True)
            with open(target_x_path, "w", encoding="utf-8") as xf:
                xf.write(env_x)
            return target_x_path
        except Exception as xe:
            print(f"⚠️ [X Scraper] 解析環境變數 X_SESSION_DATA 失敗: {xe}")
    return session_file


async def fetch_top_x_tweets(query: str, min_likes: int = 50, session_file: str = "x_session.json", sort_recent: bool = False):
    """
    透過 Playwright 載入 X (Twitter) Session Cookie 採集最新爆款推文。
    可做為 Threads / Facebook 帳號發文時的高速外部策源地。
    """
    encoded_query = urllib.parse.quote(query)
    filter_param = "&f=live" if sort_recent else ""
    url = f"https://x.com/search?q={encoded_query}{filter_param}"
    session_file = _prepare_x_session_file(session_file)

    async with async_playwright() as p:
        launch_kwargs = {
            "headless": True,
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox"
            ],
            "ignore_default_args": ["--enable-automation"]
        }
        try:
            browser = await p.chromium.launch(channel="chrome", **launch_kwargs)
        except Exception:
            browser = await p.chromium.launch(**launch_kwargs)

        context_kwargs = {
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "viewport": {"width": 1920, "height": 1080}
        }
        if session_file and os.path.exists(session_file):
            context_kwargs["storage_state"] = session_file

        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()
        await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            try:
                await page.wait_for_selector("article", timeout=12000)
            except Exception:
                pass
            await page.mouse.wheel(0, 600)
            await page.wait_for_timeout(2000)
        except Exception as e:
            await browser.close()
            raise Exception(f"無法載入 X (Twitter) 搜尋頁面: {str(e)}")

        if "login" in page.url:
            await browser.close()
            raise Exception("X (Twitter) 需要登入 Cookie 才能檢視推文！請先執行桌面【取得 X (Twitter) 登入 Cookie】小工具。")

        posts = await _extract_x_posts_from_page(page, min_likes=min_likes)
        await browser.close()
        return posts


async def fetch_x_user_tweets(handles: list, min_likes: int = 20, session_file: str = "x_session.json", limit_per_handle: int = 5) -> list:
    """
    只從使用者指定的 X (Twitter) 精選頭部帳號名單抓文 (@handle 主頁)。
    會嚴格核對推文原作者必須屬於指定白名單帳號，過濾掉轉推他人的雜訊。
    """
    clean_handles = [h.lstrip("@").strip() for h in (handles or []) if h and str(h).strip()]
    if not clean_handles:
        return []

    session_file = _prepare_x_session_file(session_file)
    all_posts = []
    seen_ids = set()

    async with async_playwright() as p:
        launch_kwargs = {
            "headless": True,
            "args": ["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            "ignore_default_args": ["--enable-automation"]
        }
        try:
            browser = await p.chromium.launch(channel="chrome", **launch_kwargs)
        except Exception:
            browser = await p.chromium.launch(**launch_kwargs)

        context_kwargs = {
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "viewport": {"width": 1920, "height": 1080}
        }
        if session_file and os.path.exists(session_file):
            context_kwargs["storage_state"] = session_file

        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()
        await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

        try:
            for handle in clean_handles:
                profile_url = f"https://x.com/{handle}"
                try:
                    await page.goto(profile_url, wait_until="domcontentloaded", timeout=25000)
                    try:
                        await page.wait_for_selector("article", timeout=12000)
                    except Exception:
                        pass
                    await page.mouse.wheel(0, 700)
                    await page.wait_for_timeout(2200)

                    if "login" in page.url:
                        print("⚠️ [X Curated] X 需要有效 Cookie 才能讀取帳號主頁，中止抓取。")
                        break

                    user_posts = await _extract_x_posts_from_page(page, min_likes=min_likes, required_handle=handle)
                    if not user_posts:
                        # 備援：若主頁剛渲染未完成，使用 X 最新搜尋 from:handle
                        search_fallback = f"https://x.com/search?q=from%3A{urllib.parse.quote(handle)}&f=live"
                        await page.goto(search_fallback, wait_until="domcontentloaded", timeout=20000)
                        try:
                            await page.wait_for_selector("article", timeout=8000)
                        except Exception:
                            pass
                        await page.wait_for_timeout(1800)
                        user_posts = await _extract_x_posts_from_page(page, min_likes=min_likes, required_handle=handle)
                    count_added = 0
                    for up in user_posts:
                        if up["id"] not in seen_ids:
                            seen_ids.add(up["id"])
                            all_posts.append(up)
                            count_added += 1
                        if count_added >= limit_per_handle:
                            break
                    print(f"✅ [X Curated] @{handle} 採集 {count_added} 篇達標推文 (≥{min_likes} 讚)")
                except Exception as he:
                    print(f"⚠️ [X Curated] @{handle} 抓取跳過: {he}")
        finally:
            await browser.close()

    return all_posts
