import os
import sys
import asyncio

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except Exception:
    pass

import facebook_playwright

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(BASE_DIR, "fb_proxy_profile")


async def main():
    proxy_cfg = facebook_playwright.get_fb_proxy_config()
    print("=" * 66)
    print(" 🌐【FB 台灣固定 ISP 代理養號 & 登入瀏覽器 (156.0.95.149)】")
    print("=" * 66)
    if proxy_cfg:
        print(f" ✅ 出口代理：{proxy_cfg['server']}（台灣台北固定 IP）")
    else:
        print(" ⚠️ 未設定 FB_PROXY_URL，將使用目前本機網路開啟！")

    os.makedirs(PROFILE_DIR, exist_ok=True)
    async_pw, use_pr = facebook_playwright.get_fb_async_playwright()

    launch_kwargs = {
        "headless": False,
        "no_viewport": True,
        "locale": "zh-TW",
        "args": ["--start-maximized", "--disable-notifications"],
    }
    if not use_pr:
        launch_kwargs["args"].append("--disable-blink-features=AutomationControlled")
    if proxy_cfg:
        launch_kwargs["proxy"] = proxy_cfg

    async with async_pw() as p:
        context = await p.chromium.launch_persistent_context(PROFILE_DIR, **launch_kwargs)
        page = context.pages[0] if context.pages else await context.new_page()
        if not use_pr:
            await page.add_init_script("delete Object.getPrototypeOf(navigator).webdriver")

        print(" 🚀 正在開啟 Facebook 首頁（使用台灣固定 IP）...")
        await page.goto("https://www.facebook.com/", wait_until="domcontentloaded", timeout=30000)

        print("\n💡 使用說明：")
        print("   1. 此視窗全程走台灣固定 IP，不會產生跨國跳 IP 風險。")
        print("   2. 養號完成要匯出給雲端跑時：在視窗確定已登入後，回到這裡按【Enter】即可存成 Cookie。")
        print("   3. 若這次只是滑動態養號不需匯出，直接關閉視窗即可。\n")

        try:
            await asyncio.get_event_loop().run_in_executor(
                None, lambda: input("👉 若要現在匯出 Cookie 給系統使用，請按【Enter】（否則直接關閉視窗）：")
            )
            sess_root = os.path.join(BASE_DIR, "facebook_session.json")
            sess_acc = os.path.join(BASE_DIR, "accounts", "acc_fb_groups", "facebook_session.json")
            os.makedirs(os.path.dirname(sess_acc), exist_ok=True)
            await context.storage_state(path=sess_root)
            await context.storage_state(path=sess_acc)
            print(f"\n🎉 已成功匯出台灣 IP 認證 Session 至：\n   - {sess_root}\n   - {sess_acc}")
        except (EOFError, KeyboardInterrupt):
            pass
        finally:
            try:
                await context.close()
            except Exception:
                pass


if __name__ == "__main__":
    asyncio.run(main())
