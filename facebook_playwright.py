import os
import sys
import asyncio
from urllib.parse import urlparse, unquote

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def get_fb_async_playwright():
    """優先載入防偵測 Patchright，未安裝時平滑回退標準 Playwright"""
    try:
        from patchright.async_api import async_playwright as pr_async_playwright
        return pr_async_playwright, True
    except ImportError:
        from playwright.async_api import async_playwright as pw_async_playwright
        return pw_async_playwright, False


def get_fb_proxy_config() -> dict:
    """從環境變數 FB_PROXY_URL 解析靜態住宅/ISP 代理設定 (支援 http://user:pass@ip:port)"""
    raw = (os.getenv("FB_PROXY_URL") or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = f"http://{raw}"
    parsed = urlparse(raw)
    if not parsed.hostname or not parsed.port:
        return None
    proxy_cfg = {"server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"}
    if parsed.username:
        proxy_cfg["username"] = unquote(parsed.username)
    if parsed.password:
        proxy_cfg["password"] = unquote(parsed.password)
    return proxy_cfg


async def open_fb_browser_context(p, session_file: str = None, is_headless: bool = True, user_agent: str = None, use_patchright: bool = True):
    """建立套用台灣靜態 Proxy 與防偵測設定的 FB 瀏覽器與分頁"""
    proxy_cfg = get_fb_proxy_config()
    launch_kwargs = {
        "headless": is_headless,
        "args": ["--no-sandbox", "--disable-notifications"],
    }
    if not use_patchright:
        launch_kwargs["args"].append("--disable-blink-features=AutomationControlled")
    if proxy_cfg:
        launch_kwargs["proxy"] = proxy_cfg

    browser = await p.chromium.launch(**launch_kwargs)
    ctx_kwargs = {
        "user_agent": user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
        "viewport": {"width": 1280, "height": 900},
        "locale": "zh-TW",
    }
    if session_file and os.path.exists(session_file):
        ctx_kwargs["storage_state"] = session_file

    context = await browser.new_context(**ctx_kwargs)
    page = await context.new_page()
    if not use_patchright:
        await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")
    return browser, context, page


async def post_to_facebook(text: str, media_path: str = None, session_file: str = "facebook_session.json", is_headless: bool = True):
    """
    透過 Patchright / Playwright 自動載入 Session Cookie 並發布貼文至 Facebook。
    支援純文字、高畫質相片、影片自動上傳。
    """
    if not os.path.exists(session_file):
        raise FileNotFoundError(f"找不到 Facebook Session 檔案：{session_file}，請先執行登入工具匯入 Cookie！")

    async_pw, use_pr = get_fb_async_playwright()
    async with async_pw() as p:
        browser, _context, page = await open_fb_browser_context(
            p, session_file=session_file, is_headless=is_headless, use_patchright=use_pr
        )

        print("正在載入 Facebook 首頁...")
        await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3000)

        # 檢查是否被登出或導向登入頁
        if "login" in page.url:
            await browser.close()
            raise Exception("Facebook Session 已失效或過期，請重新使用小工具登入 Facebook！")

        print("正在定位 Facebook 發文框 (在想些什麼？)...")
        # 尋找發文按鈕觸發器
        composer_trigger = page.locator(
            "div[role='button']:has-text('在想些什麼？'), "
            "div[role='button']:has-text('在想些什麼'), "
            "div[role='button']:has-text(\"What's on your mind\"), "
            "[aria-label*='在想些什麼'], "
            "[aria-label*=\"What's on your mind\"]"
        ).first

        try:
            await composer_trigger.wait_for(state="visible", timeout=15000)
            await composer_trigger.click()
        except Exception:
            # 備援：嘗試捲動後再次尋找
            await page.keyboard.press("PageDown")
            await page.wait_for_timeout(1000)
            await composer_trigger.click()

        print("等待發文彈窗 (Dialog) 出現...")
        dialog = page.locator("div[role='dialog']").filter(
            has=page.locator("div[role='textbox'], div[contenteditable='true']")
        ).first
        await dialog.wait_for(state="visible", timeout=15000)

        # 定位輸入框 (contenteditable 或 role=textbox)
        print("正在填入發文文案...")
        textbox = dialog.locator("div[role='textbox'], div[contenteditable='true']").first
        await textbox.wait_for(state="visible", timeout=10000)
        await textbox.click()

        # 分行輸入或聚焦後貼上，保留原有換行與排版
        # 在 Windows 上使用 fill 或直接鍵盤輸入
        lines = text.split("\n")
        for i, line in enumerate(lines):
            if line:
                await page.keyboard.type(line)
            if i < len(lines) - 1:
                await page.keyboard.down("Shift")
                await page.keyboard.press("Enter")
                await page.keyboard.up("Shift")
        
        await page.wait_for_timeout(1000)

        # 若有圖片或影片，進行上傳
        if media_path and os.path.exists(media_path):
            print(f"正在附加多媒體檔案：{media_path} ...")
            # 尋找檔案上傳 input
            file_input = dialog.locator("input[type='file'][accept*='image'], input[type='file'][accept*='video']").first
            
            # 若 dialog 內尚未渲染 input[type=file]，點擊「相片/影片」按鈕喚醒它
            if await file_input.count() == 0:
                photo_btn = dialog.locator(
                    "[aria-label*='相片/影片'], "
                    "[aria-label*='相片'], "
                    "[aria-label*='Photo/video'], "
                    "div[role='button']:has-text('相片/影片')"
                ).first
                if await photo_btn.count() > 0:
                    await photo_btn.click()
                    await page.wait_for_timeout(1500)
            
            file_input = dialog.locator("input[type='file']").first
            await file_input.set_input_files(os.path.abspath(media_path))
            print("等待媒體檔案處理與縮圖就緒...")
            await page.wait_for_timeout(5000)

        # 定位「發佈」按鈕
        print("正在點擊【發佈】提交按鈕...")
        submit_btn = dialog.locator(
            "div[aria-label='發佈'][role='button'], "
            "div[aria-label='發布'][role='button'], "
            "div[aria-label='Post'][role='button'], "
            "div[role='button']:has-text('發佈'), "
            "div[role='button']:has-text('發布'), "
            "div[role='button']:has-text('Post')"
        ).first

        await submit_btn.wait_for(state="visible", timeout=10000)
        
        # 確保按鈕不是 disabled
        for _ in range(10):
            is_disabled = await submit_btn.get_attribute("aria-disabled")
            if is_disabled != "true":
                break
            await page.wait_for_timeout(500)

        await submit_btn.click()

        # 等待彈窗消失
        print("等待發佈完成...")
        try:
            await dialog.wait_for(state="hidden", timeout=25000)
        except Exception:
            # 部分情況下 dialog 關閉較慢，等待網絡閒置
            await page.wait_for_timeout(5000)

        print("🎉 Facebook 貼文已成功發布！")
        await browser.close()
        return True


async def post_to_facebook_group(group_url: str, text: str, media_path: str = None, session_file: str = "facebook_session.json", is_headless: bool = True) -> dict:
    """
    透過 Playwright 自動導航至指定 Facebook 社團並發布差異化商品圖文，
    嘗試擷取貼文永久連結 (permalink) 回傳以供後續留言自動巡檢回覆使用。
    """
    import account_manager
    resolved_session = account_manager.materialize_session_file(
        session_file, "FACEBOOK_SESSION_DATA", "facebook_session.json"
    )
    if not resolved_session or not os.path.exists(resolved_session):
        raise FileNotFoundError(f"找不到有效 Facebook Session（{session_file} / FACEBOOK_SESSION_DATA）！")

    async_pw, use_pr = get_fb_async_playwright()
    async with async_pw() as p:
        browser, _context, page = await open_fb_browser_context(
            p, session_file=resolved_session, is_headless=is_headless, use_patchright=use_pr
        )

        captured_permalink = {"url": ""}

        async def _capture_story_url(resp):
            if "graphql" not in resp.url:
                return
            try:
                body = await resp.text()
                if '"story_create"' in body and '"url":"http' in body:
                    import re
                    m = re.search(r'"story"\s*:\s*\{[^}]*"url"\s*:\s*"(https:[^"]+)"', body)
                    if m:
                        captured_permalink["url"] = m.group(1).replace("\\/", "/").split("?")[0]
            except Exception:
                pass

        page.on("response", _capture_story_url)

        print(f"📡 [FB 社團發文] 正在載入指定社團: {group_url}")
        await page.goto(group_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3500)

        if "login" in page.url:
            await browser.close()
            raise Exception("Facebook Session 已失效或過期，請重新匯入 Facebook Cookie！")

        # 定位社團內的發文觸發器（相容繁體中文 / 英文 / 印尼文語系）
        trigger = page.locator(
            "div[role='button']:has-text('留個言吧'), "
            "div[role='button']:has-text('建立公開貼文'), "
            "div[role='button']:has-text('Write something'), "
            "div[role='button']:has-text('販售商品'), "
            "div[role='button']:has-text('Tulis sesuatu'), "
            "div[role='button']:has-text('Buat postingan publik'), "
            "[aria-label*='留個言吧'], "
            "[aria-label*='Write something'], "
            "[aria-label*='Tulis sesuatu']"
        ).first

        await trigger.wait_for(state="visible", timeout=15000)
        await trigger.evaluate("el => el.scrollIntoView({block: 'center', inline: 'center'})")
        await page.wait_for_timeout(800)
        try:
            await trigger.click(timeout=8000)
        except Exception:
            await trigger.click(force=True)

        dialog = page.locator("div[role='dialog']").filter(
            has=page.locator("div[role='textbox'], div[contenteditable='true']")
        ).first
        await dialog.wait_for(state="visible", timeout=15000)

        textbox = dialog.locator("div[role='textbox'], div[contenteditable='true']").first
        await textbox.wait_for(state="visible", timeout=10000)
        await textbox.click()

        lines = text.split("\n")
        for i, line in enumerate(lines):
            if line:
                await page.keyboard.type(line, delay=15)
            if i < len(lines) - 1:
                await page.keyboard.down("Shift")
                await page.keyboard.press("Enter")
                await page.keyboard.up("Shift")
        await page.wait_for_timeout(1000)

        if media_path and os.path.exists(media_path):
            print(f"🖼️ [FB 社團發文] 正在附加商品圖片: {media_path}")
            file_input = dialog.locator("input[type='file'][accept*='image'], input[type='file'][accept*='video']").first
            if await file_input.count() == 0:
                photo_btn = dialog.locator(
                    "[aria-label*='相片/影片'], [aria-label*='相片'], [aria-label*='Photo/video'], [aria-label*='Foto/video'], [aria-label*='Foto'], "
                    "div[role='button']:has-text('相片/影片'), div[role='button']:has-text('Foto/video')"
                ).first
                if await photo_btn.count() > 0:
                    await photo_btn.click()
                    await page.wait_for_timeout(1500)
            file_input = dialog.locator("input[type='file']").first
            await file_input.set_input_files(os.path.abspath(media_path))
            await page.wait_for_timeout(5000)

        submit_btn = dialog.locator(
            "div[aria-label='發佈'][role='button'], div[aria-label='發布'][role='button'], "
            "div[aria-label='Post'][role='button'], div[aria-label='Posting'][role='button'], "
            "div[aria-label='Kirim'][role='button']"
        ).first
        await submit_btn.wait_for(state="visible", timeout=10000)
        for _ in range(10):
            if await submit_btn.get_attribute("aria-disabled") != "true":
                break
            await page.wait_for_timeout(500)

        await submit_btn.click()
        try:
            await dialog.wait_for(state="hidden", timeout=25000)
        except Exception:
            await page.wait_for_timeout(4000)

        if await dialog.is_visible():
            print(f"⚠️ [FB 社團發文] 點擊發佈後對話框仍未關閉，取消回報成功: {group_url}")
            await browser.close()
            return {"success": False, "error": "發文對話框未關閉，貼文尚未送出", "group_url": group_url}

        await page.wait_for_timeout(2000)
        gate_text = await page.evaluate(r'''() => {
            const ds = Array.from(document.querySelectorAll('div[role="dialog"]'));
            for (const d of ds) {
                const t = (d.innerText || '').trim();
                if (/Pertanyaan Partisipasi|Participant questions|參與者問題|Setujui aturan|同意社團規則|Belum Menyetujui Aturan/i.test(t)) {
                    return t.slice(0, 200);
                }
            }
            return '';
        }''')
        if gate_text:
            print(f"⚠️ [FB 社團發文] 該社團跳出參與者問答/規則同意視窗，貼文尚未公開送出: {group_url}")
            await browser.close()
            return {
                "success": False,
                "needs_participant_approval": True,
                "error": "社團要求先完成參與者問答/同意社團規則審核，貼文未公開送出",
                "group_url": group_url,
            }

        # 優先採用 GraphQL story_create 回傳的真實 permalink，其次由頁面 DOM 擷取
        permalink = captured_permalink.get("url") or group_url
        if permalink == group_url:
            try:
                await page.wait_for_timeout(2500)
                snippet = text.splitlines()[0][:18]
                found_link = await page.evaluate(r'''(snip) => {
                    const feed = document.querySelector('div[role="feed"]');
                    const cards = feed
                        ? Array.from(feed.children)
                        : Array.from(document.querySelectorAll('div[role="article"]'));
                    for (const a of cards) {
                        if ((a.innerText || '').includes(snip)) {
                            const lnk = a.querySelector('a[href*="/posts/"], a[href*="/permalink/"]');
                            if (lnk && lnk.href) return lnk.href.split('?')[0];
                        }
                    }
                    return '';
                }''', snippet)
                if found_link:
                    permalink = found_link
            except Exception:
                pass

        print(f"🎉 [FB 社團發文] 成功發布至社團！貼文連結: {permalink}")
        await browser.close()
        return {"success": True, "permalink": permalink, "group_url": group_url}

