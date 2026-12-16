"""
總部網站「固定靜態 IP 安全登入 ＋ 自動抓 Cookie ＋ 自動同步雲端 Secret」管理器
支援平台：Threads / Facebook / Instagram / X (Twitter)
全程強制走指定台灣靜態 IP + Patchright 防指紋瀏覽器，登入完成自動偵測有效授權 Cookie，
存回本地 session.json、.env 與 GitHub Actions Secret (透過 gh CLI)。
"""

import asyncio
import base64
import datetime
import json
import os
import re
import subprocess
import time
from typing import Any, Dict, Optional

import account_manager
import proxy_browser

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILES_DIR = os.path.join(BASE_DIR, "proxy_profiles")

LOGIN_TARGET_URLS = {
    "threads": "https://www.threads.net/login",
    "facebook": "https://www.facebook.com/",
    "instagram": "https://www.instagram.com/accounts/login/",
    "x": "https://x.com/i/flow/login",
}

ENV_SECRET_MAP = {
    "threads": "THREADS_SESSION_DATA",
    "facebook": "FACEBOOK_SESSION_DATA",
    "instagram": "IG_SESSION_DATA",
    "x": "X_SESSION_DATA",
}

ROOT_SESSION_MAP = {
    "threads": "threads_session.json",
    "facebook": "facebook_session.json",
    "instagram": "ig_session.json",
    "x": "x_session.json",
}

DEFAULT_ACC_MAP = {
    "threads": "acc_primary",
    "facebook": "acc_fb_groups",
    "instagram": "acc_ig_store",
    "x": "",
}

_CURRENT_SESSION_STATE: Dict[str, Any] = {
    "active": False,
    "platform": "",
    "acc_id": "",
    "phase": "IDLE",  # IDLE | LAUNCHING | WAITING_LOGIN | CAPTURING | COMPLETED | ERROR | CANCELLED
    "message": "尚未啟動安全登入視窗",
    "exit_ip": "",
    "exit_location": "",
    "current_url": "",
    "detected_account": "",
    "captured": False,
    "gh_synced": False,
    "gh_note": "",
    "saved_files": [],
    "base64_value": "",
    "started_at": "",
    "finished_at": "",
}

_FORCE_CAPTURE_FLAG = False
_CANCEL_FLAG = False
_ACTIVE_TASK: Optional[asyncio.Task] = None


def get_login_status() -> Dict[str, Any]:
    out = dict(_CURRENT_SESSION_STATE)
    # 避免每次輪詢回傳過長 base64，僅保留長度資訊與按需預覽
    b64 = out.pop("base64_value", "")
    out["has_base64"] = bool(b64)
    out["base64_length"] = len(b64)
    return out


def _update_env_var(key: str, value: str):
    env_path = os.path.join(BASE_DIR, ".env")
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()

    found = False
    new_lines = []
    for ln in lines:
        if re.match(rf"^\s*{re.escape(key)}\s*=", ln):
            new_lines.append(f"{key}={value}")
            found = True
        else:
            new_lines.append(ln)
    if not found:
        new_lines.append(f"{key}={value}")

    with open(env_path, "w", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")
    os.environ[key] = value


def _sync_github_secret(secret_name: str, secret_value: str) -> tuple:
    """嘗試透過本地 gh CLI 自動更新 GitHub Repository Secret"""
    try:
        proc = subprocess.run(
            ["gh", "secret", "set", secret_name],
            input=secret_value,
            text=True,
            capture_output=True,
            cwd=BASE_DIR,
            timeout=20,
        )
        if proc.returncode == 0:
            return True, f"已自動同步 GitHub Secret: {secret_name}"
        return False, (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:180]
    except FileNotFoundError:
        return False, "本機未安裝 gh CLI，已存至本地 .env 與 session 檔案（可複製 Base64 手動貼入 GitHub Secrets）"
    except Exception as e:
        return False, str(e)[:180]


def _check_cookies_ready(platform: str, cookies: list, cur_url: str) -> tuple:
    """依各平台驗證 Cookie 是否已取得真正登入憑證，且頁面不在登入或驗證攔截頁"""
    low_url = (cur_url or "").lower()
    blocked_parts = ("/login", "/accounts/login", "/checkpoint", "/challenge", "two_step_verification", "/i/flow/login")
    if any(bp in low_url for bp in blocked_parts):
        return False, ""

    by_name = {c.get("name", ""): c.get("value", "") for c in cookies if c.get("value")}

    if platform == "threads":
        has_auth = bool(by_name.get("sessionid") and by_name.get("ds_user_id"))
        return has_auth, str(by_name.get("ds_user_id") or "")
    elif platform == "facebook":
        has_auth = bool(by_name.get("c_user") and by_name.get("xs"))
        return has_auth, str(by_name.get("c_user") or "")
    elif platform == "instagram":
        has_auth = bool(by_name.get("sessionid") and by_name.get("ds_user_id"))
        return has_auth, str(by_name.get("ds_user_id") or "")
    elif platform == "x":
        has_auth = bool(by_name.get("auth_token") and by_name.get("ct0"))
        return has_auth, ""
    return False, ""


async def _detect_handle_from_page(platform: str, page) -> str:
    try:
        if platform == "threads":
            h = await page.evaluate(r'''() => {
                const links = Array.from(document.querySelectorAll('a[href^="/@"]'));
                for (const a of links) {
                    const href = a.getAttribute('href') || '';
                    if (href && !href.includes('/post/')) {
                        return href.replace(/^\/@/, '').split('/')[0];
                    }
                }
                return '';
            }''')
            return (h or "").strip()
        elif platform == "facebook":
            name = await page.evaluate(r'''() => {
                const el = document.querySelector('a[aria-label*="個人檔案"], a[href*="/me"], svg[aria-label]');
                return el ? (el.getAttribute('aria-label') || '').slice(0, 40) : '';
            }''')
            return (name or "").strip()
    except Exception:
        pass
    return ""


async def _save_captured_state(platform: str, acc_id: str, context, detected_handle: str, custom_handle: str, proxy_url: str):
    state_obj = await context.storage_state()
    state_json = json.dumps(state_obj, ensure_ascii=False, indent=2)
    b64_str = base64.b64encode(state_json.encode("utf-8")).decode("utf-8")

    saved_files = []
    root_name = ROOT_SESSION_MAP.get(platform)
    if root_name:
        root_path = os.path.join(BASE_DIR, root_name)
        with open(root_path, "w", encoding="utf-8") as f:
            f.write(state_json)
        saved_files.append(root_name)

    target_acc_id = acc_id or DEFAULT_ACC_MAP.get(platform, "")
    if target_acc_id:
        acc_dir = os.path.join(BASE_DIR, "accounts", target_acc_id)
        os.makedirs(acc_dir, exist_ok=True)
        fname = "session.json" if platform == "threads" else ROOT_SESSION_MAP.get(platform, "session.json")
        acc_sess_path = os.path.join(acc_dir, fname)
        with open(acc_sess_path, "w", encoding="utf-8") as f:
            f.write(state_json)
        saved_files.append(os.path.join("accounts", target_acc_id, fname).replace("\\", "/"))

        # 自動清除舊錯誤旗標並更新帳號設定（如新 Threads handle + 重新啟用）
        err_file = os.path.join(acc_dir, "error.json")
        if os.path.exists(err_file):
            try:
                os.remove(err_file)
            except Exception:
                pass

        acc = account_manager.get_account(target_acc_id)
        if acc:
            clean_handle = (custom_handle or detected_handle or "").lstrip("@").strip()
            if platform == "threads" and clean_handle and not clean_handle.isdigit():
                game_lbl = acc.get("game_name", "傳說對決")
                acc["name"] = f"{clean_handle} ({game_lbl})"
            acc["enabled"] = True
            account_manager.save_account(acc, session_data_str=state_json if platform == "threads" else None)
            account_manager.update_account_status(
                target_acc_id,
                "登入完成",
                f"已透過台灣固定 IP 重新登入 {platform.upper()} 並同步新 Cookie！",
                state="SUCCESS",
            )

    secret_key = ENV_SECRET_MAP.get(platform)
    gh_ok, gh_note = False, ""
    if secret_key:
        _update_env_var(secret_key, b64_str)
        gh_ok, gh_note = _sync_github_secret(secret_key, b64_str)

    if proxy_url:
        _update_env_var("PROXY_URL", proxy_url)
        _update_env_var("FB_PROXY_URL", proxy_url)
        _update_env_var("THREADS_PROXY_URL", proxy_url)
        _sync_github_secret("PROXY_URL", proxy_url)
        _sync_github_secret("FB_PROXY_URL", proxy_url)
        _sync_github_secret("THREADS_PROXY_URL", proxy_url)

    return saved_files, b64_str, gh_ok, gh_note


async def _run_login_browser_worker(platform: str, acc_id: str, proxy_url: str, custom_handle: str):
    global _FORCE_CAPTURE_FLAG, _CANCEL_FLAG

    _CURRENT_SESSION_STATE.update({
        "active": True,
        "platform": platform,
        "acc_id": acc_id,
        "phase": "LAUNCHING",
        "message": "正在透過台灣固定靜態 IP 啟動安全防指紋瀏覽器...",
        "exit_ip": "",
        "exit_location": "",
        "current_url": "",
        "detected_account": custom_handle or "",
        "captured": False,
        "gh_synced": False,
        "gh_note": "",
        "saved_files": [],
        "base64_value": "",
        "started_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "finished_at": "",
    })

    # 先驗證代理 IP
    ip_info = await asyncio.to_thread(proxy_browser.verify_proxy_egress_ip, proxy_url, platform)
    if ip_info.get("ok"):
        _CURRENT_SESSION_STATE["exit_ip"] = ip_info.get("query", "")
        _CURRENT_SESSION_STATE["exit_location"] = f"{ip_info.get('country', '')} {ip_info.get('city', '')}".strip()

    profile_dir = os.path.join(PROFILES_DIR, platform)
    os.makedirs(profile_dir, exist_ok=True)
    proxy_cfg = proxy_browser.parse_playwright_proxy(proxy_url)

    async_pw, use_pr = proxy_browser.get_stealth_async_playwright()
    try:
        async with async_pw() as p:
            launch_kwargs = {
                "user_data_dir": profile_dir,
                "headless": False,
                "viewport": {"width": 1280, "height": 880},
                "locale": "zh-TW",
                "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
                "args": ["--no-sandbox", "--disable-notifications"],
            }
            if not use_pr:
                launch_kwargs["args"].append("--disable-blink-features=AutomationControlled")
            if proxy_cfg:
                launch_kwargs["proxy"] = proxy_cfg

            context = await p.chromium.launch_persistent_context(**launch_kwargs)
            page = context.pages[0] if context.pages else await context.new_page()
            if not use_pr:
                await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

            target_url = LOGIN_TARGET_URLS.get(platform, "https://www.threads.net/login")
            _CURRENT_SESSION_STATE["phase"] = "WAITING_LOGIN"
            _CURRENT_SESSION_STATE["message"] = (
                f"已開啟 {platform.upper()} 登入視窗（出口 IP：{_CURRENT_SESSION_STATE['exit_ip'] or '代理設定'}）。"
                "請在彈出的視窗手動完成登入與驗證，系統將自動偵測並抓取 Cookie！"
            )

            try:
                await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass

            deadline = time.time() + 600  # 最多等待 10 分鐘
            while time.time() < deadline:
                if _CANCEL_FLAG:
                    _CURRENT_SESSION_STATE["phase"] = "CANCELLED"
                    _CURRENT_SESSION_STATE["message"] = "已手動取消登入視窗。"
                    break

                try:
                    cur_url = page.url or ""
                    _CURRENT_SESSION_STATE["current_url"] = cur_url
                    cookies = await context.cookies()
                except Exception:
                    _CURRENT_SESSION_STATE["phase"] = "ERROR"
                    _CURRENT_SESSION_STATE["message"] = "瀏覽器視窗已關閉，未完成 Cookie 擷取。"
                    break

                is_ready, uid = _check_cookies_ready(platform, cookies, cur_url)
                if _FORCE_CAPTURE_FLAG or is_ready:
                    _CURRENT_SESSION_STATE["phase"] = "CAPTURING"
                    _CURRENT_SESSION_STATE["message"] = "偵測到登入成功！正在穩定擷取 Cookie 並同步雲端..."
                    await asyncio.sleep(2.2)

                    detected = await _detect_handle_from_page(platform, page)
                    final_id = custom_handle or detected or uid or platform
                    _CURRENT_SESSION_STATE["detected_account"] = final_id

                    saved_files, b64_str, gh_ok, gh_note = await _save_captured_state(
                        platform, acc_id, context, detected, custom_handle, proxy_url
                    )
                    _CURRENT_SESSION_STATE.update({
                        "phase": "COMPLETED",
                        "captured": True,
                        "saved_files": saved_files,
                        "base64_value": b64_str,
                        "gh_synced": gh_ok,
                        "gh_note": gh_note,
                        "message": f"✅ 已自動抓到 {platform.upper()} Cookie（帳號：{final_id}），已綁定固定 IP 準備運行！",
                        "finished_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    })
                    await asyncio.sleep(1.5)
                    break

                await asyncio.sleep(1.5)

            try:
                await context.close()
            except Exception:
                pass
    except Exception as e:
        _CURRENT_SESSION_STATE["phase"] = "ERROR"
        _CURRENT_SESSION_STATE["message"] = f"啟動固定 IP 登入視窗失敗: {e}"
    finally:
        _CURRENT_SESSION_STATE["active"] = False
        _FORCE_CAPTURE_FLAG = False
        _CANCEL_FLAG = False


async def start_static_ip_login_session(platform: str, acc_id: str = "", proxy_url: str = "", custom_handle: str = "") -> Dict[str, Any]:
    global _ACTIVE_TASK, _FORCE_CAPTURE_FLAG, _CANCEL_FLAG

    plat = (platform or "threads").strip().lower()
    if plat not in LOGIN_TARGET_URLS:
        return {"ok": False, "error": f"不支援的平台: {plat}"}

    if _ACTIVE_TASK and not _ACTIVE_TASK.done():
        _CANCEL_FLAG = True
        await asyncio.sleep(1.2)

    resolved_proxy = proxy_browser.get_proxy_url(platform=plat, override_url=proxy_url)
    if not resolved_proxy:
        return {"ok": False, "error": "尚未設定靜態代理 IP (PROXY_URL / FB_PROXY_URL)！"}

    _FORCE_CAPTURE_FLAG = False
    _CANCEL_FLAG = False
    _ACTIVE_TASK = asyncio.create_task(
        _run_login_browser_worker(plat, acc_id, resolved_proxy, custom_handle)
    )
    return {"ok": True, "platform": plat, "proxy_used": resolved_proxy.split("@")[-1]}


def trigger_force_capture() -> Dict[str, Any]:
    global _FORCE_CAPTURE_FLAG
    if not _CURRENT_SESSION_STATE.get("active"):
        return {"ok": False, "message": "目前沒有開啟中的登入視窗"}
    _FORCE_CAPTURE_FLAG = True
    return {"ok": True, "message": "已送出立即擷取指令..."}


def cancel_login_session() -> Dict[str, Any]:
    global _CANCEL_FLAG
    _CANCEL_FLAG = True
    return {"ok": True, "message": "正在關閉登入視窗..."}
