"""
Unified Stealth Browser & Static Residential Proxy Manager + Circuit Breaker
統一管理 Patchright 防指紋瀏覽器、台灣固定靜態 IP 代理 (THREADS_PROXY_URL / FB_PROXY_URL / PROXY_URL)、
Meta 帳號登入健康度熔斷檢查與 Discord 緊急通報。
"""

import os
from urllib.parse import urlparse, unquote
import requests


def _load_env_if_needed():
    try:
        from dotenv import load_dotenv
        load_dotenv(".env", override=False)
    except Exception:
        pass


def get_proxy_url(platform: str = "default", override_url: str = "") -> str:
    """依平台優先順序解析固定靜態 Proxy URL（若未個別指定則共用 FB_PROXY_URL / PROXY_URL）"""
    _load_env_if_needed()
    if override_url and override_url.strip():
        return override_url.strip()

    plat = (platform or "default").strip().lower()
    env_candidates = []
    if plat == "threads":
        env_candidates = ["THREADS_PROXY_URL", "PROXY_URL", "FB_PROXY_URL"]
    elif plat in ("facebook", "fb"):
        env_candidates = ["FB_PROXY_URL", "PROXY_URL", "THREADS_PROXY_URL"]
    elif plat in ("instagram", "ig"):
        env_candidates = ["IG_PROXY_URL", "PROXY_URL", "FB_PROXY_URL"]
    elif plat == "x":
        env_candidates = ["X_PROXY_URL", "PROXY_URL", "FB_PROXY_URL"]
    else:
        env_candidates = ["PROXY_URL", "FB_PROXY_URL", "THREADS_PROXY_URL"]

    for key in env_candidates:
        val = (os.getenv(key) or "").strip()
        if val:
            return val
    return ""


def parse_playwright_proxy(raw_url: str) -> dict:
    """將 http://user:pass@ip:port 解析為 Playwright / Patchright proxy dict"""
    raw = (raw_url or "").strip()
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


def get_stealth_async_playwright():
    """優先載入防偵測 Patchright，未安裝時平滑回退標準 Playwright"""
    try:
        from patchright.async_api import async_playwright as pr_async_playwright
        return pr_async_playwright, True
    except ImportError:
        from playwright.async_api import async_playwright as pw_async_playwright
        return pw_async_playwright, False


async def open_stealth_browser_context(
    p,
    platform: str = "threads",
    session_file: str = None,
    is_headless: bool = True,
    user_agent: str = None,
    proxy_url: str = "",
    use_patchright: bool = True,
    extra_args: list = None,
):
    """開啟統一套用台灣靜態 Proxy 與防指紋設定的瀏覽器 Context 與 Page"""
    raw_proxy = get_proxy_url(platform=platform, override_url=proxy_url)
    proxy_cfg = parse_playwright_proxy(raw_proxy)

    args = ["--no-sandbox", "--disable-notifications", "--disable-dev-shm-usage"]
    if extra_args:
        for a in extra_args:
            if a not in args:
                args.append(a)
    if not use_patchright and "--disable-blink-features=AutomationControlled" not in args:
        args.append("--disable-blink-features=AutomationControlled")

    launch_kwargs = {"headless": is_headless, "args": args}
    if proxy_cfg:
        launch_kwargs["proxy"] = proxy_cfg

    browser = await p.chromium.launch(**launch_kwargs)
    ctx_kwargs = {
        "user_agent": user_agent
        or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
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


async def check_meta_session_health(page, platform: str = "threads") -> tuple:
    """
    檢查頁面是否觸發登入失效 / 安全驗證 / 停權檢查。
    回傳 (is_healthy: bool, reason: str)
    """
    cur_url = (page.url or "").lower()
    bad_url_markers = [
        "/login",
        "/accounts/login",
        "/checkpoint",
        "/challenge",
        "two_step_verification",
        "/recover",
        "/suspended",
        "/disabled",
    ]
    for m in bad_url_markers:
        if m in cur_url:
            return False, f"網址被導向驗證/登入頁 ({page.url})"

    try:
        login_inputs = await page.locator("input[name='username'], input[name='email'], input[type='password']").count()
        if login_inputs > 0 and ("login" in cur_url or platform.lower() in ("threads", "instagram", "fb", "facebook")):
            body_txt = await page.evaluate("() => (document.body.innerText || '').slice(0, 300)")
            if any(k in body_txt for k in ("Log in", "登入", "Sign up", "Continue with Instagram", "使用 Instagram 帳號繼續")):
                return False, f"偵測到未登入/登入表單畫面 ({page.url})"
    except Exception:
        pass

    return True, "OK"


def send_discord_alert(title: str, message: str, color: int = 0xED4245, footer_text: str = "HQ 安全與營運警報系統") -> bool:
    """透過 DISCORD_WEBHOOK_URL 推播緊急警報、變動通知或人工客服接手請求"""
    _load_env_if_needed()
    webhook_url = (os.getenv("DISCORD_WEBHOOK_URL") or "").strip()
    if not webhook_url:
        return False

    payload = {
        "embeds": [
            {
                "title": title[:240],
                "description": message[:3800],
                "color": color,
                "footer": {"text": footer_text},
            }
        ]
    }
    try:
        resp = requests.post(webhook_url, json=payload, timeout=12)
        return resp.status_code in (200, 204)
    except Exception:
        return False


def verify_proxy_egress_ip(proxy_url: str = "", platform: str = "default") -> dict:
    """測試指定靜態代理實際連外 IP 與國家地區"""
    raw = get_proxy_url(platform=platform, override_url=proxy_url)
    if not raw:
        return {"ok": False, "error": "尚未設定 Proxy URL", "proxy_configured": False}
    if "://" not in raw:
        raw = f"http://{raw}"
    try:
        resp = requests.get(
            "http://ip-api.com/json/?fields=status,country,countryCode,regionName,city,isp,proxy,hosting,query",
            proxies={"http": raw, "https": raw},
            timeout=12,
        )
        if resp.status_code == 200:
            data = resp.json()
            return {"ok": data.get("status") == "success", "proxy_configured": True, **data}
        return {"ok": False, "proxy_configured": True, "error": f"HTTP {resp.status_code}"}
    except Exception as e:
        return {"ok": False, "proxy_configured": True, "error": str(e)}


class SessionInvalidatedError(Exception):
    """當 Meta / 社群 Session 失效或進入驗證頁時拋出，用於立即熔斷防連環撞鎖"""
    pass
