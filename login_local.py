import asyncio
import os
import sys
import subprocess
from playwright.async_api import async_playwright

# 強制 Windows 終端機使用 UTF-8
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

SESSION_FILE = "threads_session.json"

async def main():
    print("=" * 65)
    print(" 🚀【Threads 矩陣社群帳號 — 一鍵 Session Cookie 登入工具】")
    print("=" * 65)
    print("即將為您彈出 Chrome 瀏覽器視窗，請在視窗內登入您的 Threads 帳號。")
    print("（若有發送 SMS 簡訊驗證碼或兩步驟驗證，請正常在瀏覽器內輸入）\n")

    profile_dir = os.path.abspath("chrome_login_profile")
    os.makedirs(profile_dir, exist_ok=True)
    launch_kwargs = {
        "headless": False,
        "no_viewport": True,
        "ignore_default_args": ["--enable-automation"],
        "args": ["--start-maximized", "--disable-blink-features=AutomationControlled"],
    }
    async with async_playwright() as p:
        try:
            context = await p.chromium.launch_persistent_context(profile_dir, channel="chrome", **launch_kwargs)
        except Exception:
            context = await p.chromium.launch_persistent_context(profile_dir, **launch_kwargs)
        page = context.pages[0] if context.pages else await context.new_page()
        await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

        print("[步驟 1/3] 正在開啟 Threads 登入頁面...")
        await page.goto("https://www.threads.com/login")

        print("[步驟 2/3] 請在彈出的瀏覽器中登入您的 Threads 帳號。")
        print("⚠️ 提醒：Threads 未登入前也會顯示首頁動態，請務必看到右上角已經沒有「登入 / Log in」按鈕，且左下角或個人頁確定已登入！")
        while True:
            input("\n👉 確認已經完全登入後，請在此視窗按下【Enter】鍵：")
            cookies = await context.cookies()
            has_session = any(c.get("name") == "sessionid" and c.get("value") for c in cookies)
            has_uid = any(c.get("name") == "ds_user_id" and c.get("value") for c in cookies)
            if has_session and has_uid:
                break
            print("\n⚠️ 尚未偵測到登入成功的 Session（缺少 sessionid / ds_user_id）！")
            print("   請檢查瀏覽器視窗是否還在登入頁、或點擊「用帳號密碼登入」完成驗證後再按一次【Enter】。")

        print("\n[步驟 3/3] 正在擷取與儲存 Session 與 Cookie...")
        await context.storage_state(path=SESSION_FILE)
        acc_primary_session = os.path.join("accounts", "acc_primary", "session.json")
        if os.path.isdir(os.path.dirname(acc_primary_session)):
            await context.storage_state(path=acc_primary_session)
        
        # 讀取剛剛產生的 session 內容
        session_text = ""
        try:
            with open(SESSION_FILE, "r", encoding="utf-8") as f:
                session_text = f.read()
        except Exception as e:
            print(f"讀取 Session 失敗: {e}")

        # 自動複製至 Windows 剪貼簿 (便利性升級)
        copied_to_clipboard = False
        if session_text:
            try:
                p_clip = subprocess.Popen(['clip.exe'], stdin=subprocess.PIPE, shell=True)
                p_clip.communicate(input=session_text.encode('utf-16le'))
                copied_to_clipboard = True
            except Exception:
                try:
                    subprocess.run(
                        ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value (Get-Content -Raw -Encoding utf8 threads_session.json)"],
                        check=False
                    )
                    copied_to_clipboard = True
                except Exception:
                    pass

        print("\n" + "=" * 65)
        print(" 🎉 登入成功！Session 已成功擷取！")
        if copied_to_clipboard:
            print(" 📋【超方便】：Session 內容已自動複製到您的剪貼簿！")
            print("    👉 您現在只需打開主控台 (http://127.0.0.1:8000)")
            print("    👉 點擊「➕ 新增社群帳號工作台」，在 Cookie 欄位按 Ctrl + V 貼上即可！")
        else:
            print(f" 檔案已儲存至：{os.path.abspath(SESSION_FILE)}")
            print(" 請將該檔案內容複製並貼入主控台。")
        print("=" * 65 + "\n")

        await context.close()

if __name__ == "__main__":
    asyncio.run(main())
