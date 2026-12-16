import os
import sys
import json
import subprocess
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import asyncio
import datetime
try:
    from dotenv import load_dotenv
    load_dotenv(".env", override=True)
except Exception:
    pass

import account_manager
import ai_engine
import change_monitor
import hq_inbox
import proxy_browser
import session_login_manager
import threads_commenter
import threads_learner
import threads_metrics_scraper

app = FastAPI(title="全自動社群商務與流量總部 (HQ)")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(auto_scheduler_daemon())

async def run_daily_bio_sync(acc_id: str):
    """每日固定時間 AI 自動推演並同步更新 Bio"""
    try:
        acc = account_manager.get_account(acc_id)
        if not acc:
            return
        campaign_status = account_manager.get_account_campaign_status(acc_id)
        persona = account_manager.get_account_persona(acc_id)
        global_settings = account_manager.get_global_settings()
        new_bio = ai_engine.generate_human_persona_bio(
            game_name=acc.get("game_name", "遊戲"),
            persona=persona,
            campaign_status=campaign_status,
            config=global_settings
        )
        if new_bio:
            account_manager.update_account_bio(acc_id, new_bio)
            session_path = account_manager.get_account_session_path(acc_id)
            if session_path and acc.get("target_platform", "Threads").lower() == "threads":
                from threads_playwright import update_threads_bio
                await update_threads_bio(new_bio, session_file=session_path)
                print(f"🎉 [Daily Bio Sync] 帳號【{acc.get('name')}】Bio 每日自動同步完成！")
    except Exception as e:
        print(f"⚠️ [Daily Bio Sync Error] 帳號 {acc_id} 自動更新 Bio 異常: {e}")

async def auto_scheduler_daemon():
    """24/7 背景排程巡航守護進程：支援常規定時巡航、爆款插隊與每日 Bio 自動同步"""
    await asyncio.sleep(3)
    print("🕒 [Auto Scheduler] 24/7 自動巡航排程守護進程已啟動！")
    loop_count = 0
    while True:
        try:
            all_accs = account_manager.get_accounts()
            # 1. 常規排程檢測 (每 30 秒)
            due_accounts = account_manager.get_due_accounts()
            for acc in due_accounts:
                acc_id = acc["id"]
                acc_name = acc.get("name", acc_id)
                print(f"⏰ [Auto Scheduler] 帳號【{acc_name}】排程時間到 ({acc.get('next_run')})，常規自動點火！")
                account_manager.mark_account_run_completed(acc_id)
                env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
                subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "main.py"), "--account", acc_id], cwd=BASE_DIR, env=env)
                await asyncio.sleep(2)

            # 2. 破裂級爆款雷達插隊檢測 (每 15 分鐘 = 30次輪詢)
            loop_count += 1
            if loop_count % 30 == 0:
                for acc in all_accs:
                    if acc.get("enabled", True) and account_manager.is_fast_track_allowed(acc["id"]):
                        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
                        subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "main.py"), "--account", acc["id"], "--fast-track"], cwd=BASE_DIR, env=env)
                        await asyncio.sleep(2)

            # 3. 每 2~3 天個人主頁貼文真實成效巡檢 (讚/留言/轉發/小飛機 - 燈塔三發布驗收)
            if loop_count % 2880 == 180:  # 每 24 小時檢測一次
                for acc in all_accs:
                    if acc.get("enabled", True) and acc.get("target_platform", "Threads").lower() == "threads":
                        print(f"📊 [Metrics Scraper] 帳號【{acc.get('name')}】執行貼文真實成效數據抓取...")
                        asyncio.create_task(threads_metrics_scraper.scrape_profile_posts_metrics(acc["id"]))

        except Exception as e:
            print(f"⚠️ [Auto Scheduler Error] {e}")
        await asyncio.sleep(30)

@app.get("/api/analytics")
async def get_analytics_api():
    """回傳矩陣營運情報簡報數據"""
    return JSONResponse(account_manager.get_analytics_summary())

REGIONS = [
    "台灣 (繁體中文)",
    "越南 (Tiếng Việt)",
    "日本 (日本語)",
    "韓國 (한국어)",
    "香港 (繁體中文)",
    "北美 (English)"
]

@app.get("/api/data")
async def get_dashboard_data():
    """回傳所有帳號、狀態與全域設定，供前端動態渲染與輪詢"""
    accounts = account_manager.get_accounts()
    global_settings = account_manager.get_global_settings()
    
    accounts_detail = []
    for acc in accounts:
        acc_id = acc["id"]
        status = account_manager.get_account_status(acc_id)
        error = account_manager.get_account_error(acc_id)
        session_content = account_manager.get_account_session_content(acc_id)
        has_session = bool(session_content)
        today_comments = threads_commenter.get_today_comment_count(acc_id)

        accounts_detail.append({
            **acc,
            "has_session": has_session,
            "session_length": len(session_content) if has_session else 0,
            "status": status,
            "error": error,
            "today_comments": today_comments
        })

    return JSONResponse({
        "global_settings": global_settings,
        "accounts": accounts_detail
    })

@app.post("/api/global-settings")
async def save_global_settings_api(request: Request):
    data = await request.json()
    account_manager.save_global_settings(data)
    return JSONResponse({"status": "success", "message": "全域 AI 設定已儲存"})

@app.get("/api/global-cookies")
async def get_global_cookies_api():
    return JSONResponse({
        "x": account_manager.get_global_cookie("x"),
        "facebook_scraper": account_manager.get_global_cookie("facebook_scraper")
    })

@app.post("/api/global-cookies/save")
async def save_global_cookie_api(request: Request):
    data = await request.json()
    platform = data.get("platform")
    cookie_data = data.get("cookie_data", "")
    if platform in ["x", "facebook_scraper"]:
        account_manager.save_global_cookie(platform, cookie_data)
        plat_label = "X (Twitter)" if platform == "x" else "Facebook 爬文"
        return JSONResponse({"status": "success", "message": f"{plat_label} 爬蟲 Cookie 已成功儲存！"})
    return JSONResponse({"status": "error", "message": "未知的平台代碼"}, status_code=400)

@app.post("/api/accounts/save")
async def save_account_api(request: Request):
    payload = await request.json()
    session_data = payload.pop("session_data", None)
    acc_id = account_manager.save_account(payload, session_data_str=session_data)
    return JSONResponse({"status": "success", "account_id": acc_id})

@app.post("/api/accounts/{acc_id}/toggle")
async def toggle_account_api(acc_id: str):
    acc = account_manager.get_account(acc_id)
    if acc:
        acc["enabled"] = not acc.get("enabled", True)
        account_manager.save_account(acc)
        return JSONResponse({"status": "success", "enabled": acc["enabled"]})
    return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)

@app.post("/api/accounts/{acc_id}/delete")
async def delete_account_api(acc_id: str):
    account_manager.delete_account(acc_id)
    return JSONResponse({"status": "success"})

@app.get("/api/accounts/{acc_id}/session")
async def get_session_api(acc_id: str):
    session_content = account_manager.get_account_session_content(acc_id)
    return JSONResponse({"session": session_content})

@app.post("/api/accounts/{acc_id}/trigger")
async def trigger_account_api(acc_id: str):
    """為指定單一帳號在背景觸發執行"""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "main.py"), "--account", acc_id], cwd=BASE_DIR, env=env)
    return JSONResponse({"status": "triggered", "account_id": acc_id})

@app.post("/api/trigger-all")
async def trigger_all_api():
    """為所有已啟用的帳號在背景觸發批次執行"""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    subprocess.Popen([sys.executable, os.path.join(BASE_DIR, "main.py"), "--all"], cwd=BASE_DIR, env=env)
    return JSONResponse({"status": "triggered_all"})

@app.get("/api/accounts/{acc_id}/milestones")
async def get_milestones_api(acc_id: str):
    """獲取指定帳號的重大事件日曆、當前戰役狀態與 AI 探測候選"""
    milestones = account_manager.get_account_milestones(acc_id)
    campaign_status = account_manager.get_account_campaign_status(acc_id)
    discovered = account_manager.get_discovered_milestones(acc_id)
    return JSONResponse({
        "milestones": milestones,
        "campaign_status": campaign_status,
        "discovered": discovered
    })

@app.post("/api/accounts/{acc_id}/milestones/save")
async def save_milestone_api(acc_id: str, request: Request):
    data = await request.json()
    saved = account_manager.add_or_update_milestone(acc_id, data)
    return JSONResponse({"status": "success", "milestone": saved})

@app.post("/api/accounts/{acc_id}/milestones/delete")
async def delete_milestone_api(acc_id: str, request: Request):
    data = await request.json()
    m_id = data.get("id")
    if m_id:
        account_manager.delete_milestone(acc_id, m_id)
    return JSONResponse({"status": "success"})

@app.post("/api/accounts/{acc_id}/milestones/approve-discovered")
async def approve_discovered_api(acc_id: str, request: Request):
    data = await request.json()
    disc_id = data.get("id")
    if disc_id:
        success = account_manager.approve_discovered_milestone(acc_id, disc_id)
        return JSONResponse({"status": "success" if success else "error"})
    return JSONResponse({"status": "error", "message": "缺少事件 ID"}, status_code=400)

@app.get("/api/accounts/{acc_id}/persona")
async def get_persona_api(acc_id: str):
    """獲取指定帳號的玩家人設、當前 Bio、戰役狀態與覆盤歷史"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    persona = account_manager.get_account_persona(acc_id)
    reflections = account_manager.get_account_reflections(acc_id)
    campaign_status = account_manager.get_account_campaign_status(acc_id)
    return JSONResponse({
        "persona": persona,
        "reflections": reflections,
        "campaign_status": campaign_status,
        "strategy_prompt": acc.get("strategy_prompt", ""),
        "game_name": acc.get("game_name", ""),
        "current_bio": persona.get("current_bio", ""),
        "bio_auto_update": acc.get("bio_auto_update", True),
        "bio_update_time": acc.get("bio_update_time", "09:00")
    })

@app.post("/api/accounts/{acc_id}/persona/save")
async def save_persona_api(acc_id: str, request: Request):
    """保存玩家 Bio 設定與每日自動更新排程"""
    data = await request.json()
    acc = account_manager.get_account(acc_id)
    if acc:
        if "bio_auto_update" in data:
            acc["bio_auto_update"] = bool(data["bio_auto_update"])
        if "bio_update_time" in data:
            acc["bio_update_time"] = str(data["bio_update_time"]).strip()
        account_manager.save_account(acc)
    
    if "current_bio" in data:
        account_manager.update_account_bio(acc_id, data["current_bio"])
    
    account_manager.save_account_persona(acc_id, data)
    return JSONResponse({"status": "success"})

@app.post("/api/accounts/{acc_id}/generate-bio")
async def generate_bio_api(acc_id: str):
    """AI 根據真人人設與當前重大戰役倒數，推演生活感 Bio"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    persona = account_manager.get_account_persona(acc_id)
    campaign_status = account_manager.get_account_campaign_status(acc_id)
    global_settings = account_manager.get_global_settings()
    new_bio = ai_engine.generate_human_persona_bio(
        game_name=acc.get("game_name", "遊戲"),
        persona=persona,
        campaign_status=campaign_status,
        config=global_settings
    )
    return JSONResponse({"status": "success", "bio": new_bio})

@app.post("/api/accounts/{acc_id}/sync-bio")
async def sync_bio_api(acc_id: str, request: Request):
    """一鍵調用 Playwright 將新 Bio 同步更新至 Threads 個人主頁"""
    data = await request.json()
    bio_text = data.get("bio", "").strip()
    if not bio_text:
        return JSONResponse({"status": "error", "message": "Bio 內容不可為空"}, status_code=400)
    
    session_path = account_manager.get_account_session_path(acc_id)
    if not session_path:
        return JSONResponse({"status": "error", "message": "此帳號尚未設定 Threads Session"}, status_code=400)
    
    try:
        from threads_playwright import update_threads_bio
        success = await update_threads_bio(bio_text, session_file=session_path)
        if success:
            account_manager.update_account_bio(acc_id, bio_text)
            return JSONResponse({"status": "success", "message": "Bio 已成功同步至 Threads 個人主頁！"})
        else:
            return JSONResponse({"status": "error", "message": "未能於 Threads 頁面找到 Bio 編輯對話框"})
    except Exception as e:
        return JSONResponse({"status": "error", "message": f"同步失敗: {str(e)}"})

@app.post("/api/accounts/{acc_id}/run-reflection")
async def run_reflection_api(acc_id: str):
    """執行 AI 每週營運覆盤與防過度擬合演算法"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    
    # 抓取該帳號近期發布紀錄
    acc_dir = os.path.join(account_manager.ACCOUNTS_DIR, acc_id)
    acc_analytics_file = os.path.join(acc_dir, "analytics.json")
    history_posts = []
    if os.path.exists(acc_analytics_file):
        try:
            with open(acc_analytics_file, "r", encoding="utf-8") as f:
                history_posts = json.load(f)
        except Exception:
            pass

    persona = account_manager.get_account_persona(acc_id)
    campaign_status = account_manager.get_account_campaign_status(acc_id)
    global_settings = account_manager.get_global_settings()
    global_settings["GAME_NAME"] = acc.get("game_name", "遊戲")

    reflection_res = ai_engine.run_weekly_reflection(
        acc_id=acc_id,
        posts_history=history_posts,
        current_strategy=acc.get("strategy_prompt", ""),
        persona=persona,
        campaign_status=campaign_status,
        config=global_settings
    )

    account_manager.add_account_reflection(acc_id, reflection_res)
    return JSONResponse({"status": "success", "reflection": reflection_res})

@app.get("/api/accounts/{acc_id}/comments")
async def get_account_comments_api(acc_id: str):
    """取得帳號的海巡留言設定、近期記錄與爆款偷師金句庫數據"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    history = threads_commenter.load_comment_history(acc_id)
    today_count = threads_commenter.get_today_comment_count(acc_id)
    kb = threads_learner.load_knowledge_base(acc_id)
    golden_quotes = kb.get("golden_comments", [])
    topic_seeds = kb.get("viral_topic_seeds", [])
    return JSONResponse({
        "status": "success",
        "comment_agent_enabled": acc.get("comment_agent_enabled", True),
        "comment_daily_limit": int(acc.get("comment_daily_limit") or 15),
        "comment_single_limit": int(acc.get("comment_single_limit") or 2),
        "comment_keywords": acc.get("comment_keywords", []),
        "last_comment_time": acc.get("last_comment_time", ""),
        "today_count": today_count,
        "golden_quotes_count": len(golden_quotes),
        "topic_seeds_count": len(topic_seeds),
        "history": history[-30:][::-1]
    })

@app.post("/api/accounts/{acc_id}/comments/save")
async def save_account_comments_api(acc_id: str, request: Request):
    """保存帳號海巡關鍵字與限制設定"""
    data = await request.json()
    account_manager.save_comment_settings(acc_id, data)
    return JSONResponse({"status": "success", "message": "海巡設定已成功儲存！"})

@app.post("/api/accounts/{acc_id}/comments/patrol")
async def trigger_account_comments_patrol_api(acc_id: str):
    """手動一鍵觸發一次 Threads 海巡獲客留言"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    single_limit = int(acc.get("comment_single_limit") or 2)
    try:
        res = await threads_commenter.run_threads_patrol_async(acc_id, max_comments=single_limit)
        return JSONResponse(res)
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=500)

@app.post("/api/accounts/{acc_id}/learn")
async def trigger_threads_learn_api(acc_id: str):
    """手動觸發 Threads 爆款偷師學習與金句庫提煉"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    try:
        res = await threads_learner.run_daily_threads_learning(acc_id)
        return JSONResponse(res)
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=500)

@app.post("/api/accounts/{acc_id}/scrape-metrics")
async def trigger_threads_metrics_scrape_api(acc_id: str):
    """手動觸發個人主頁貼文真實成效數據抓取 (讚數、留言、轉發、小飛機、瀏覽量)"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    try:
        res = await threads_metrics_scraper.scrape_profile_posts_metrics(acc_id)
        return JSONResponse(res)
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=500)

@app.get("/api/accounts/{acc_id}/metrics")
async def get_threads_metrics_api(acc_id: str):
    """取得個人主頁貼文真實成效數據與金句庫數據"""
    acc = account_manager.get_account(acc_id)
    if not acc:
        return JSONResponse({"status": "error", "message": "帳號不存在"}, status_code=404)
    metrics_data = threads_metrics_scraper.load_metrics(acc_id)
    kb = threads_learner.load_knowledge_base(acc_id)
    return JSONResponse({
        "status": "success",
        "metrics": metrics_data,
        "knowledge_base": kb
    })


@app.get("/api/exceptions")
async def get_exceptions_api():
    """回傳每日待審查例外清單 (燈塔二 Option A)"""
    import rule_engine
    return JSONResponse(rule_engine.load_exceptions())

@app.post("/api/exceptions/{ex_id}/resolve")
async def resolve_exception_api(ex_id: str, request: Request):
    """人工裁決例外清單中的貼文 (APPROVED / REJECTED)"""
    import rule_engine
    data = await request.json()
    action = data.get("action", "REJECTED")
    note = data.get("note", "")
    exs = rule_engine.load_exceptions()
    found = False
    for e in exs:
        if e.get("exception_id") == ex_id:
            e["status"] = action
            e["resolution_note"] = note
            e["resolved_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            found = True
            break
    if found:
        rule_engine.save_exceptions(exs)
        return JSONResponse({"status": "success", "message": f"例外已更新為: {action}"})
    return JSONResponse({"status": "error", "message": "找不到該例外紀錄"}, status_code=404)

@app.get("/api/rules")
async def get_rules_api():
    """回傳當前規則庫 (燈塔二)"""
    import rule_engine
    return JSONResponse(rule_engine.load_rules())

@app.post("/api/rules/save")
async def save_rules_api(request: Request):
    """保存規則庫更新"""
    import rule_engine
    data = await request.json()
    rule_engine.save_rules(data)
    return JSONResponse({"status": "success", "message": "規則庫已成功儲存！"})


@app.get("/api/hq/overview")
async def get_hq_overview_api():
    """總部網站：回傳靜態 Proxy 狀態、登入進度與各平台連線摘要"""
    raw_proxy = proxy_browser.get_proxy_url("default")
    masked_proxy = raw_proxy
    if "@" in raw_proxy and "://" in raw_proxy:
        scheme, rest = raw_proxy.split("://", 1)
        creds, host = rest.split("@", 1)
        user = creds.split(":")[0]
        masked_proxy = f"{scheme}://{user}:***@{host}"

    return JSONResponse({
        "proxy_configured": bool(raw_proxy),
        "proxy_masked": masked_proxy,
        "proxy_raw": raw_proxy,
        "login_status": session_login_manager.get_login_status(),
        "watchlist_count": len(change_monitor.load_watchlist()),
        "inbox_items_count": len(hq_inbox.collect_unified_inbox(limit_per_source=15)),
    })


@app.post("/api/hq/proxy-test")
async def test_and_save_proxy_api(request: Request):
    """驗證指定靜態代理 IP 並寫入 .env 與雲端 Secret（若有變動）"""
    data = await request.json()
    proxy_url = (data.get("proxy_url") or "").strip() or proxy_browser.get_proxy_url("default")
    res = await asyncio.to_thread(proxy_browser.verify_proxy_egress_ip, proxy_url, "default")
    if res.get("ok") and data.get("save", False) and proxy_url:
        for k in ("PROXY_URL", "FB_PROXY_URL", "THREADS_PROXY_URL"):
            session_login_manager._update_env_var(k, proxy_url)
            session_login_manager._sync_github_secret(k, proxy_url)
        res["saved"] = True
    return JSONResponse(res)


@app.post("/api/hq/login-start")
async def start_hq_login_api(request: Request):
    """透過台灣固定靜態 IP 開啟 Patchright 登入視窗並啟動自動抓 Cookie 監聽"""
    data = await request.json()
    platform = (data.get("platform") or "threads").strip().lower()
    acc_id = (data.get("acc_id") or "").strip()
    proxy_url = (data.get("proxy_url") or "").strip()
    custom_handle = (data.get("custom_handle") or "").strip()
    res = await session_login_manager.start_static_ip_login_session(
        platform=platform, acc_id=acc_id, proxy_url=proxy_url, custom_handle=custom_handle
    )
    status_code = 200 if res.get("ok") else 400
    return JSONResponse(res, status_code=status_code)


@app.get("/api/hq/login-status")
async def get_hq_login_status_api():
    return JSONResponse(session_login_manager.get_login_status())


@app.get("/api/hq/login-base64")
async def get_hq_login_base64_api():
    b64 = session_login_manager._CURRENT_SESSION_STATE.get("base64_value", "")
    plat = session_login_manager._CURRENT_SESSION_STATE.get("platform", "")
    secret_name = session_login_manager.ENV_SECRET_MAP.get(plat, "SESSION_DATA")
    return JSONResponse({"secret_name": secret_name, "base64": b64})


@app.post("/api/hq/login-capture-now")
async def force_hq_login_capture_api():
    return JSONResponse(session_login_manager.trigger_force_capture())


@app.post("/api/hq/login-cancel")
async def cancel_hq_login_api():
    return JSONResponse(session_login_manager.cancel_login_session())


@app.get("/api/hq/inbox")
async def get_hq_inbox_api(platform: str = "all"):
    items = hq_inbox.collect_unified_inbox(limit_per_source=30)
    if platform and platform != "all":
        if platform == "handoff":
            items = [i for i in items if i.get("needs_handoff")]
        else:
            items = [i for i in items if i.get("platform_key") == platform]
    return JSONResponse({"items": items, "total": len(items)})


@app.get("/api/hq/watchlist")
async def get_hq_watchlist_api():
    return JSONResponse({
        "watchlist": change_monitor.load_watchlist(),
        "state": change_monitor.load_monitor_state(),
    })


@app.post("/api/hq/watchlist/save")
async def save_hq_watchlist_api(request: Request):
    data = await request.json()
    items = data.get("watchlist")
    if isinstance(items, list):
        change_monitor.save_watchlist(items)
        return JSONResponse({"status": "success", "watchlist": items})
    return JSONResponse({"status": "error", "message": "格式錯誤"}, status_code=400)


@app.post("/api/hq/watchlist/check-now")
async def trigger_hq_watchlist_check_api():
    res = await asyncio.to_thread(change_monitor.run_change_monitor_check, True)
    return JSONResponse(res)


HQ_PANELS_HTML = """
            <!-- Mobile Header (collapses below lg, matching recent.design < 1024px) -->
            <div class="lg:hidden flex items-center justify-between border-b border-black/[0.08] pb-3.5 mb-4">
                <div class="flex items-center gap-2.5">
                    <div class="w-7 h-7 rounded-[7px] bg-[#0b0b0b] text-white flex items-center justify-center font-bold text-xs tracking-tight">H</div>
                    <span class="text-[15px] font-semibold tracking-tight text-[#0b0b0b]">HQ Studio</span>
                </div>
                <div class="flex items-center gap-2">
                    <button onclick="switchHqTab('login')" class="rd-pill-white h-7 px-3 text-[12px] font-medium">IP 登入</button>
                    <button id="btn-trigger-all-mobile" onclick="triggerAllAccounts()" class="rd-pill-dark h-7 px-3 text-[12px] font-medium">一鍵點火</button>
                </div>
            </div>

            <!-- Sticky Editorial Header & Pill Filter Bar -->
            <div class="sticky top-0 z-20 bg-white/95 backdrop-blur-md pt-1 pb-4 border-b border-black/[0.07] space-y-3.5">
                <div class="flex flex-wrap items-center justify-between gap-3">
                    <div class="flex flex-wrap items-baseline gap-2.5">
                        <h1 class="text-[18px] font-semibold tracking-tight text-[#0b0b0b]">社群商務與流量總部</h1>
                        <span class="text-[13px] text-black/50">IG 官方賣場 · Threads 靜態 IP 運作 · FB 三社團矩陣</span>
                    </div>
                    <div class="flex items-center gap-2">
                        <button onclick="openAddAccountModal()" class="rd-pill-white h-7 px-3 text-[12px] font-medium flex items-center gap-1" title="新增社群帳號工作台">
                            <span>+ 新增工作台</span>
                        </button>
                        <button id="btn-trigger-all" onclick="triggerAllAccounts()" class="rd-pill-dark h-7 px-3.5 text-[12px] font-medium flex items-center gap-1">
                            <span>⚡ 一鍵點火</span>
                        </button>
                    </div>
                </div>

                <!-- Minimal 4-Tab Pill Filter Bar -->
                <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex flex-wrap items-center gap-2">
                        <button id="hq-tab-accounts" onclick="switchHqTab('accounts')" class="rd-pill-dark h-7 px-3 text-[13px] font-medium">
                            帳號矩陣
                        </button>
                        <button id="hq-tab-login" onclick="switchHqTab('login')" class="rd-pill-soft h-7 px-3 text-[13px] font-medium">
                            固定 IP 登入 &amp; Cookie
                        </button>
                        <button id="hq-tab-inbox" onclick="switchHqTab('inbox')" class="rd-pill-soft h-7 px-3 text-[13px] font-medium flex items-center gap-1.5">
                            <span>統一客服收件匣</span>
                            <span id="badge-hq-handoff" class="text-[11px] font-mono px-1.5 rounded-full bg-black/[0.07] text-[#0b0b0b]">0</span>
                        </button>
                        <button id="hq-tab-watch" onclick="switchHqTab('watch')" class="rd-pill-soft h-7 px-3 text-[13px] font-medium">
                            官網變動監控
                        </button>
                    </div>
                    <span class="hidden sm:inline-flex items-center gap-1.5 text-[12px] text-black/45 font-mono">
                        <span class="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>
                        <span>24/7 自動巡航 · 2.5s 同步</span>
                    </span>
                </div>
            </div>
"""

HQ_LOGIN_INBOX_WATCH_HTML = """
            <!-- =================== HQ Panel 2: 固定 IP 安全登入與自動抓 Cookie 中心 =================== -->
            <div id="hq-panel-login" class="hidden space-y-5">
                <div class="rd-card p-5 space-y-4">
                    <div class="flex flex-col md:flex-row md:items-center justify-between gap-3 border-b border-black/[0.06] pb-4">
                        <div>
                            <h2 class="text-[15px] font-semibold tracking-tight text-[#0b0b0b]">
                                台灣靜態住宅 / ISP 固定 IP 設定與測試
                            </h2>
                            <p class="text-[12px] text-black/50 mt-1">
                                所有瀏覽器登入與後續 Threads / FB 雲端自動發文、海巡均強制走此組固定 IP，杜絕跨國跳 IP 觸發帳號鎖定。
                            </p>
                        </div>
                        <span id="hq-proxy-badge" class="text-[11px] px-3 py-1 rounded-full bg-black/[0.04] border border-black/[0.08] font-mono text-[#0b0b0b] shrink-0">讀取中...</span>
                    </div>

                    <div class="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
                        <div class="md:col-span-3">
                            <label class="block text-[11px] font-medium text-black/55 mb-1.5">固定靜態 Proxy URL（格式：<code class="text-[#0b0b0b] bg-black/[0.05] px-1.5 py-0.5 rounded">http://帳號:密碼@IP:Port</code>）</label>
                            <input id="hq-proxy-input" type="text" placeholder="http://user:pass@156.0.95.149:50100" class="rd-input w-full px-3.5 py-2 text-[12px] font-mono">
                        </div>
                        <button onclick="testAndSaveProxy()" class="rd-pill-dark h-9 px-4 text-[12px] font-medium whitespace-nowrap">
                            驗證 IP 並儲存套用
                        </button>
                    </div>
                    <div id="hq-proxy-result" class="hidden rd-widget text-[12px] p-3 font-mono text-[#0b0b0b]"></div>
                </div>

                <!-- 平台選擇登入卡片 -->
                <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <!-- Threads 登入卡 -->
                    <div class="rd-card p-5 space-y-3.5 hover:border-black/20 transition">
                        <div class="flex items-center justify-between gap-3">
                            <div class="flex items-center gap-3">
                                <span class="w-8 h-8 rounded-[8px] bg-[#0b0b0b] text-white text-[12px] font-bold flex items-center justify-center shrink-0">TH</span>
                                <div>
                                    <h3 class="text-[14px] font-semibold text-[#0b0b0b]">Threads 帳號登入 &amp; 綁定</h3>
                                    <p class="text-[11px] text-black/50">更換全新 Threads 帳號，自動寫入 acc_primary 並啟用排程</p>
                                </div>
                            </div>
                        </div>
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                            <input id="login-handle-threads" type="text" placeholder="選填新帳號代號 (如 @new_aov)" class="rd-input px-3 py-2 text-[12px]">
                            <select id="login-acc-threads" class="rd-input px-3 py-2 text-[12px]">
                                <option value="acc_primary">綁定至 acc_primary (Threads 主號)</option>
                            </select>
                        </div>
                        <button onclick="startStaticLogin('threads')" class="rd-pill-dark w-full h-9 text-[12px] font-medium">
                            走固定 IP 開啟 Threads 登入（自動抓 Cookie）
                        </button>
                    </div>

                    <!-- Facebook 登入卡 -->
                    <div class="rd-card p-5 space-y-3.5 hover:border-black/20 transition">
                        <div class="flex items-center gap-3">
                            <span class="w-8 h-8 rounded-[8px] bg-blue-50 text-blue-700 border border-blue-200/70 text-[12px] font-bold flex items-center justify-center shrink-0">FB</span>
                            <div>
                                <h3 class="text-[14px] font-semibold text-[#0b0b0b]">Facebook 帳號登入 &amp; 綁定</h3>
                                <p class="text-[11px] text-black/50">綁定 fightforss003@gmail.com 至三大買賣社團矩陣 (acc_fb_groups)</p>
                            </div>
                        </div>
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                            <input id="login-handle-facebook" type="text" placeholder="備註帳號 (例: fightforss003)" class="rd-input px-3 py-2 text-[12px]">
                            <select id="login-acc-facebook" class="rd-input px-3 py-2 text-[12px]">
                                <option value="acc_fb_groups">綁定至 acc_fb_groups (FB 社團矩陣)</option>
                            </select>
                        </div>
                        <button onclick="startStaticLogin('facebook')" class="rd-pill-white w-full h-9 text-[12px] font-medium text-[#0b0b0b]">
                            走固定 IP 開啟 Facebook 登入（自動抓 Cookie）
                        </button>
                    </div>

                    <!-- Instagram 登入卡 -->
                    <div class="rd-card p-5 space-y-3.5 hover:border-black/20 transition">
                        <div class="flex items-center gap-3">
                            <span class="w-8 h-8 rounded-[8px] bg-rose-50 text-rose-700 border border-rose-200/70 text-[12px] font-bold flex items-center justify-center shrink-0">IG</span>
                            <div>
                                <h3 class="text-[14px] font-semibold text-[#0b0b0b]">Instagram 帳號登入 &amp; Cookie 備份</h3>
                                <p class="text-[11px] text-black/50">IG 發文／留言／私訊目前走官方 Graph API，亦可同時登入備存 Cookie</p>
                            </div>
                        </div>
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                            <input id="login-handle-instagram" type="text" placeholder="IG 帳號 (例: @nightlight_gameshop)" class="rd-input px-3 py-2 text-[12px]">
                            <select id="login-acc-instagram" class="rd-input px-3 py-2 text-[12px]">
                                <option value="acc_ig_store">綁定至 acc_ig_store (IG 商業賣場)</option>
                            </select>
                        </div>
                        <button onclick="startStaticLogin('instagram')" class="rd-pill-white w-full h-9 text-[12px] font-medium text-[#0b0b0b]">
                            走固定 IP 開啟 IG 登入（自動抓 Cookie）
                        </button>
                    </div>

                    <!-- X 登入卡 -->
                    <div class="rd-card p-5 space-y-3.5 hover:border-black/20 transition">
                        <div class="flex items-center gap-3">
                            <span class="w-8 h-8 rounded-[8px] bg-black/[0.04] text-[#0b0b0b] border border-black/[0.08] text-[13px] font-bold flex items-center justify-center shrink-0">𝕏</span>
                            <div>
                                <h3 class="text-[14px] font-semibold text-[#0b0b0b]">X (Twitter) 情報爬蟲帳號刷新</h3>
                                <p class="text-[11px] text-black/50">刷新 X Cookie 以穩定抓取 @aovmodeling 最新拆包圖文與影片</p>
                            </div>
                        </div>
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                            <input id="login-handle-x" type="text" placeholder="備註 X 帳號 (選填)" class="rd-input px-3 py-2 text-[12px]">
                            <select id="login-acc-x" class="rd-input px-3 py-2 text-[12px]">
                                <option value="">全域情報採集憑證 (X_SESSION_DATA)</option>
                            </select>
                        </div>
                        <button onclick="startStaticLogin('x')" class="rd-pill-white w-full h-9 text-[12px] font-medium text-[#0b0b0b]">
                            走固定 IP 開啟 X 登入（自動抓 Cookie）
                        </button>
                    </div>
                </div>

                <!-- 即時 Cookie 抓取進度監控區 -->
                <div class="rd-card p-5 space-y-3.5">
                    <div class="flex flex-wrap items-center justify-between gap-2">
                        <div class="flex items-center gap-2.5">
                            <span class="w-2 h-2 rounded-full bg-emerald-500"></span>
                            <span class="text-[14px] font-semibold text-[#0b0b0b]">即時登入與 Cookie 自動擷取狀態</span>
                            <span id="hq-login-phase" class="text-[11px] font-mono px-2.5 py-0.5 rounded-full bg-black/[0.05] text-[#0b0b0b]">IDLE</span>
                        </div>
                        <div class="flex items-center gap-2">
                            <button onclick="forceCaptureLogin()" class="rd-pill-dark h-7 px-3 text-[12px] font-medium">手動立即擷取</button>
                            <button onclick="cancelStaticLogin()" class="rd-pill-soft h-7 px-3 text-[12px] font-medium">取消關閉</button>
                        </div>
                    </div>
                    <p id="hq-login-message" class="rd-widget text-[12px] text-black/75 p-3">尚未啟動安全登入視窗。點擊上方任一平台即可彈出台灣固定 IP 瀏覽器。</p>
                    <div id="hq-login-meta" class="grid grid-cols-1 sm:grid-cols-3 gap-3 text-[11px] font-mono text-black/50">
                        <div class="rd-widget p-2.5">出口 IP：<span id="hq-login-ip" class="text-[#0b0b0b] font-medium">--</span></div>
                        <div class="rd-widget p-2.5">偵測帳號：<span id="hq-login-account" class="text-emerald-700 font-medium">--</span></div>
                        <div class="rd-widget p-2.5">雲端同步：<span id="hq-login-gh" class="text-[#0b0b0b] font-medium">--</span></div>
                    </div>
                    <div id="hq-login-b64-bar" class="hidden flex items-center justify-between gap-3 bg-emerald-50 border border-emerald-200 rounded-[10px] p-3 text-xs">
                        <span id="hq-login-saved-files" class="text-emerald-800 font-mono truncate"></span>
                        <button onclick="copyLatestSessionBase64()" class="rd-pill-dark h-7 px-3 text-[12px] font-medium shrink-0">複製 Base64 備份</button>
                    </div>
                </div>
            </div>

            <!-- =================== HQ Panel 3: 統一客服收件匣 (Chatwoot 精華) =================== -->
            <div id="hq-panel-inbox" class="hidden space-y-4">
                <div class="rd-card p-5 flex flex-wrap items-center justify-between gap-3">
                    <div>
                        <h2 class="text-[15px] font-semibold tracking-tight text-[#0b0b0b]">三平台統一客服與對話收件匣</h2>
                        <p class="text-[12px] text-black/50 mt-0.5">整合 IG 留言/私訊、FB 社團留言/私訊、Threads 多輪聊群紀錄；偵測議價即刻發送 Discord 轉人工警報。</p>
                    </div>
                    <div class="flex flex-wrap items-center gap-1.5 text-[12px]">
                        <button onclick="loadHqInbox('all')" class="rd-pill-dark h-7 px-3 font-medium">全部</button>
                        <button onclick="loadHqInbox('handoff')" class="rd-pill-white h-7 px-3 font-medium text-amber-700">議價待接手</button>
                        <button onclick="loadHqInbox('ig')" class="rd-pill-soft h-7 px-3 font-medium">IG</button>
                        <button onclick="loadHqInbox('fb')" class="rd-pill-soft h-7 px-3 font-medium">FB</button>
                        <button onclick="loadHqInbox('threads')" class="rd-pill-soft h-7 px-3 font-medium">Threads</button>
                    </div>
                </div>
                <div id="hq-inbox-list" class="space-y-2.5 text-xs">
                    <div class="rd-card text-center py-8 text-black/40">載入統一收件匣中...</div>
                </div>
            </div>

            <!-- =================== HQ Panel 4: 官網與競品變動監控 (Changedetection 精華) =================== -->
            <div id="hq-panel-watch" class="hidden space-y-4">
                <div class="rd-card p-5 space-y-4">
                    <div class="flex flex-wrap items-center justify-between gap-3">
                        <div>
                            <h2 class="text-[15px] font-semibold tracking-tight text-[#0b0b0b]">24H 官網公告與情報頁變動監控</h2>
                            <p class="text-[12px] text-black/50 mt-0.5">Scrapling + AI Diff 比對頁面文字變化，偵測更新即摘要通知 Discord ＆ 納入 Threads 高優先素材。</p>
                        </div>
                        <button onclick="triggerWatchCheck()" class="rd-pill-dark h-8 px-4 text-[12px] font-medium">
                            立即掃描全站變化
                        </button>
                    </div>

                    <div class="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                        <input id="watch-new-name" type="text" placeholder="監控名稱 (例: 傳說改版情報網)" class="rd-input px-3 py-2 text-[12px]">
                        <input id="watch-new-url" type="url" placeholder="https://..." class="rd-input px-3 py-2 text-[12px]">
                        <button onclick="addWatchTarget()" class="rd-pill-white h-9 px-4 text-[12px] font-medium text-[#0b0b0b]">新增監控網址</button>
                    </div>
                </div>

                <div id="hq-watch-list" class="space-y-2.5 text-xs">
                    <div class="rd-card text-center py-8 text-black/40">載入監控清冊中...</div>
                </div>
            </div>
"""

HQ_SCRIPT_JS = """
            let hqWatchlistCache = [];
            let loginPollHandle = null;

            function switchHqTab(tab) {
                const panels = {
                    accounts: document.getElementById('hq-panel-accounts'),
                    login: document.getElementById('hq-panel-login'),
                    inbox: document.getElementById('hq-panel-inbox'),
                    watch: document.getElementById('hq-panel-watch')
                };
                const btns = {
                    accounts: document.getElementById('hq-tab-accounts'),
                    login: document.getElementById('hq-tab-login'),
                    inbox: document.getElementById('hq-tab-inbox'),
                    watch: document.getElementById('hq-tab-watch')
                };
                const sideBtns = {
                    accounts: document.getElementById('side-nav-accounts'),
                    login: document.getElementById('side-nav-login'),
                    inbox: document.getElementById('side-nav-inbox'),
                    watch: document.getElementById('side-nav-watch')
                };

                Object.keys(panels).forEach(k => {
                    if (panels[k]) panels[k].classList.toggle('hidden', k !== tab);
                    if (btns[k]) {
                        const baseTail = ' h-7 px-3 text-[13px] font-medium' + (k === 'inbox' ? ' flex items-center gap-1.5' : '');
                        btns[k].className = (k === tab ? 'rd-pill-dark' : 'rd-pill-soft') + baseTail;
                        if (k === 'inbox') {
                            const hb = document.getElementById('badge-hq-handoff');
                            if (hb) {
                                hb.className = k === tab
                                    ? 'text-[11px] font-mono px-1.5 rounded-full bg-white/20 text-white'
                                    : 'text-[11px] font-mono px-1.5 rounded-full bg-black/[0.07] text-[#0b0b0b]';
                            }
                        }
                    }
                    if (sideBtns[k]) {
                        const dot = sideBtns[k].querySelector('.nav-dot');
                        if (k === tab) {
                            sideBtns[k].className = 'w-full flex items-center justify-between py-1 text-[13px] font-medium text-[#0b0b0b] transition';
                            if (dot) dot.classList.remove('hidden');
                        } else {
                            sideBtns[k].className = 'w-full flex items-center justify-between py-1 text-[13px] font-normal text-black/50 hover:text-[#0b0b0b] transition';
                            if (dot) dot.classList.add('hidden');
                        }
                    }
                });
                if (tab === 'login') loadHqOverview();
                if (tab === 'inbox') loadHqInbox('all');
                if (tab === 'watch') loadHqWatchlist();
            }

            async function loadHqOverview() {
                try {
                    const res = await fetch('/api/hq/overview');
                    const d = await res.json();
                    const inp = document.getElementById('hq-proxy-input');
                    if (inp && !inp.value && d.proxy_raw) inp.value = d.proxy_raw;
                    const badge = document.getElementById('hq-proxy-badge');
                    if (badge) {
                        badge.textContent = d.proxy_configured ? ('已綁定: ' + d.proxy_masked) : '尚未設定靜態 IP';
                    }
                    const sideProxy = document.getElementById('side-proxy-label');
                    if (sideProxy && d.proxy_masked) {
                        const hostOnly = d.proxy_masked.includes('@') ? d.proxy_masked.split('@')[1] : d.proxy_masked;
                        sideProxy.textContent = hostOnly;
                    }
                    if (d.login_status) renderLoginStatus(d.login_status);
                } catch (e) { console.error('HQ overview error:', e); }
            }

            async function testAndSaveProxy() {
                const inp = document.getElementById('hq-proxy-input');
                const box = document.getElementById('hq-proxy-result');
                box.classList.remove('hidden');
                box.textContent = '⏳ 正在透過該組靜態 IP 連線測速與驗證地理位置...';
                try {
                    const res = await fetch('/api/hq/proxy-test', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ proxy_url: inp.value.trim(), save: true })
                    });
                    const d = await res.json();
                    if (d.ok) {
                        box.innerHTML = `<span class="text-emerald-700 font-semibold">✅ 驗證成功並已儲存套用</span> · 出口 IP: <b>${escapeHtml(d.query || '')}</b> · 地區: ${escapeHtml((d.country || '') + ' ' + (d.city || ''))} · ISP: ${escapeHtml(d.isp || '')}`;
                        loadHqOverview();
                    } else {
                        box.innerHTML = `<span class="text-rose-600 font-semibold">❌ 代理驗證失敗：</span> ${escapeHtml(d.error || '未知錯誤')}`;
                    }
                } catch (e) {
                    box.innerHTML = `<span class="text-rose-600 font-semibold">❌ 連線錯誤：</span> ${escapeHtml(String(e))}`;
                }
            }

            async function startStaticLogin(platform) {
                const proxyUrl = (document.getElementById('hq-proxy-input')?.value || '').trim();
                const accId = document.getElementById('login-acc-' + platform)?.value || '';
                const customHandle = (document.getElementById('login-handle-' + platform)?.value || '').trim();
                try {
                    const res = await fetch('/api/hq/login-start', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ platform, acc_id: accId, proxy_url: proxyUrl, custom_handle: customHandle })
                    });
                    const d = await res.json();
                    if (!res.ok) {
                        alert(d.error || '啟動登入視窗失敗');
                        return;
                    }
                    if (loginPollHandle) clearInterval(loginPollHandle);
                    pollLoginStatus();
                    loginPollHandle = setInterval(pollLoginStatus, 1500);
                } catch (e) {
                    alert('啟動請求失敗: ' + e);
                }
            }

            async function pollLoginStatus() {
                try {
                    const res = await fetch('/api/hq/login-status');
                    const d = await res.json();
                    renderLoginStatus(d);
                    if (!d.active && loginPollHandle && d.phase !== 'LAUNCHING' && d.phase !== 'WAITING_LOGIN') {
                        clearInterval(loginPollHandle);
                        loginPollHandle = null;
                        fetchDashboardData();
                    }
                } catch (e) { console.error(e); }
            }

            function renderLoginStatus(d) {
                const phaseEl = document.getElementById('hq-login-phase');
                const msgEl = document.getElementById('hq-login-message');
                const ipEl = document.getElementById('hq-login-ip');
                const accEl = document.getElementById('hq-login-account');
                const ghEl = document.getElementById('hq-login-gh');
                const b64Bar = document.getElementById('hq-login-b64-bar');
                const savedEl = document.getElementById('hq-login-saved-files');
                if (!phaseEl) return;

                phaseEl.textContent = d.phase || 'IDLE';
                msgEl.textContent = d.message || '';
                ipEl.textContent = d.exit_ip ? `${d.exit_ip} (${d.exit_location || ''})` : '--';
                accEl.textContent = d.detected_account || '--';
                ghEl.textContent = d.captured ? (d.gh_synced ? '✅ 已同步 GitHub Secrets' : ('本地已存 (' + (d.gh_note || '') + ')')) : '--';

                if (d.captured && d.has_base64) {
                    b64Bar.classList.remove('hidden');
                    savedEl.textContent = '已寫入檔案: ' + (d.saved_files || []).join(', ');
                } else {
                    b64Bar.classList.add('hidden');
                }
            }

            async function forceCaptureLogin() {
                const res = await fetch('/api/hq/login-capture-now', { method: 'POST' });
                const d = await res.json();
                alert(d.message || '已送出');
            }

            async function cancelStaticLogin() {
                await fetch('/api/hq/login-cancel', { method: 'POST' });
                pollLoginStatus();
            }

            async function copyLatestSessionBase64() {
                const res = await fetch('/api/hq/login-base64');
                const d = await res.json();
                if (!d.base64) return alert('尚未擷取到 Base64 Cookie');
                await navigator.clipboard.writeText(d.base64);
                alert(`已複製 ${d.secret_name} 的 Base64！貼到 GitHub Secrets 即可覆蓋雲端。`);
            }

            async function loadHqInbox(platform = 'all') {
                const box = document.getElementById('hq-inbox-list');
                if (!box) return;
                try {
                    const res = await fetch('/api/hq/inbox?platform=' + encodeURIComponent(platform));
                    const d = await res.json();
                    const items = d.items || [];
                    const handoffCnt = items.filter(i => i.needs_handoff).length;
                    const badge = document.getElementById('badge-hq-handoff');
                    if (badge && platform === 'all') badge.textContent = String(handoffCnt);

                    if (items.length === 0) {
                        box.innerHTML = '<div class="text-center py-10 text-black/40">目前此分類尚無對話或留言互動紀錄。</div>';
                        return;
                    }
                    box.innerHTML = items.map(it => `
                        <div class="rd-card p-4 space-y-2.5 ${it.needs_handoff ? 'border-amber-400 bg-amber-50/30' : ''}">
                            <div class="flex flex-wrap items-center justify-between gap-2">
                                <div class="flex items-center gap-2">
                                    <span class="px-2 py-0.5 rounded-full bg-black/[0.06] text-[#0b0b0b] font-medium text-[11px]">${escapeHtml(it.platform)}</span>
                                    <span class="font-semibold text-[#0b0b0b]">${escapeHtml(it.customer)}</span>
                                    <span class="px-2 py-0.5 rounded-full text-[11px] font-medium ${it.needs_handoff ? 'bg-amber-100 text-amber-900 border border-amber-300' : 'bg-emerald-50 text-emerald-800 border border-emerald-200'}">${escapeHtml(it.tag)}</span>
                                </div>
                                <span class="text-[11px] font-mono text-black/40">${escapeHtml(it.timestamp || '')}</span>
                            </div>
                            <div class="bg-black/[0.025] rounded-lg px-3 py-2 text-[#0b0b0b]">
                                <span class="text-black/45 mr-1">對方</span>${escapeHtml(it.customer_text || '')}
                            </div>
                            <div class="bg-white border border-black/[0.07] rounded-lg px-3 py-2 text-black/80">
                                <span class="text-black/45 mr-1">AI</span>${escapeHtml(it.bot_reply || '（尚無回覆）')}
                            </div>
                        </div>
                    `).join('');
                } catch (e) {
                    box.innerHTML = '<div class="text-rose-600 p-4">載入收件匣失敗</div>';
                }
            }

            async function loadHqWatchlist() {
                const box = document.getElementById('hq-watch-list');
                if (!box) return;
                try {
                    const res = await fetch('/api/hq/watchlist');
                    const d = await res.json();
                    hqWatchlistCache = d.watchlist || [];
                    const state = d.state || {};
                    if (hqWatchlistCache.length === 0) {
                        box.innerHTML = '<div class="text-center py-10 text-black/40">尚未新增任何監控網址。</div>';
                        return;
                    }
                    box.innerHTML = hqWatchlistCache.map((w, idx) => {
                        const st = state[w.id] || {};
                        return `
                            <div class="py-3.5 px-2 hover:bg-black/[0.02] -mx-2 px-3 rounded-lg transition space-y-1.5">
                                <div class="flex flex-wrap items-center justify-between gap-2">
                                    <div class="flex flex-wrap items-center gap-2">
                                        <span class="font-semibold text-[#0b0b0b]">${escapeHtml(w.name)}</span>
                                        <a href="${escapeHtml(w.url)}" target="_blank" class="text-black/45 hover:text-[#0b0b0b] hover:underline font-mono text-[11px]">${escapeHtml(w.url)} ↗</a>
                                    </div>
                                    <div class="flex items-center gap-2.5">
                                        <span class="px-2 py-0.5 rounded-full bg-black/[0.05] text-[11px] font-mono text-[#0b0b0b]">${escapeHtml(st.last_status || 'PENDING')}</span>
                                        <button onclick="removeWatchTarget(${idx})" class="text-rose-600 hover:text-rose-700 text-[11px]">移除</button>
                                    </div>
                                </div>
                                <p class="text-black/75 text-[12px] leading-relaxed">${escapeHtml(st.last_summary || '尚未掃描，可點擊右上方「立即掃描變化」。')}</p>
                                <div class="text-[11px] font-mono text-black/40">最近檢查：${escapeHtml(st.last_checked || '--')} · 引擎：${escapeHtml(st.engine || '--')}</div>
                            </div>
                        `;
                    }).join('');
                } catch (e) { console.error(e); }
            }

            async function addWatchTarget() {
                const name = document.getElementById('watch-new-name').value.trim();
                const url = document.getElementById('watch-new-url').value.trim();
                if (!name || !url) return alert('請填寫監控名稱與網址');
                hqWatchlistCache.push({ id: 'watch_' + Date.now(), name, url, enabled: true });
                await fetch('/api/hq/watchlist/save', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ watchlist: hqWatchlistCache })
                });
                document.getElementById('watch-new-name').value = '';
                document.getElementById('watch-new-url').value = '';
                loadHqWatchlist();
            }

            async function removeWatchTarget(idx) {
                hqWatchlistCache.splice(idx, 1);
                await fetch('/api/hq/watchlist/save', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ watchlist: hqWatchlistCache })
                });
                loadHqWatchlist();
            }

            async function triggerWatchCheck() {
                const box = document.getElementById('hq-watch-list');
                box.innerHTML = '<div class="text-center py-10 text-black/60">⏳ 正在透過 Scrapling 掃描全站並比對變化...</div>';
                await fetch('/api/hq/watchlist/check-now', { method: 'POST' });
                loadHqWatchlist();
            }
"""


@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    regions_json = json.dumps(REGIONS, ensure_ascii=False)
    hq_panels_html = HQ_PANELS_HTML
    hq_login_inbox_watch_html = HQ_LOGIN_INBOX_WATCH_HTML
    hq_script_js = HQ_SCRIPT_JS
    
    html_content = f"""
    <!DOCTYPE html>
    <html lang="zh-TW">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>HQ Studio · 社群商務與流量總部</title>
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
        <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Noto+Sans+TC:wght@400;500;600;700&display=swap" rel="stylesheet">
        <script src="https://cdn.tailwindcss.com"></script>
        <style>
            :root {{
                --rd-bg: #ffffff;
                --rd-ink: #0b0b0b;
                --rd-muted: rgba(0, 0, 0, 0.486);
                --rd-subtle: rgba(0, 0, 0, 0.267);
                --rd-surface: rgba(0, 0, 0, 0.024);
                --rd-pill: rgba(0, 0, 0, 0.055);
                --rd-pill-hover: rgba(0, 0, 0, 0.09);
                --rd-border: rgba(0, 0, 0, 0.08);
            }}
            html, body {{
                background: var(--rd-bg);
                color: var(--rd-ink);
                font-family: "Inter", "Noto Sans TC", ui-sans-serif, system-ui, -apple-system, sans-serif;
                -webkit-font-smoothing: antialiased;
                font-size: 13px;
                line-height: 1.45;
            }}
            ::-webkit-scrollbar {{ width: 6px; height: 6px; }}
            ::-webkit-scrollbar-track {{ background: #ffffff; }}
            ::-webkit-scrollbar-thumb {{ background: rgba(0,0,0,0.14); border-radius: 9999px; }}
            ::-webkit-scrollbar-thumb:hover {{ background: rgba(0,0,0,0.26); }}

            .rd-card {{
                background: #ffffff;
                border: 1px solid var(--rd-border);
                border-radius: 10px;
                transition: border-color 0.16s cubic-bezier(.2,0,0,1), box-shadow 0.16s cubic-bezier(.2,0,0,1), transform 0.12s cubic-bezier(.2,0,0,1);
            }}
            .rd-card:hover {{
                border-color: rgba(0, 0, 0, 0.16);
                box-shadow: 0 2px 10px -2px rgba(0, 0, 0, 0.06);
            }}
            .rd-widget {{
                background: var(--rd-surface);
                border: 1px solid rgba(0, 0, 0, 0.055);
                border-radius: 10px;
            }}
            .rd-input {{
                background: #ffffff;
                color: var(--rd-ink);
                border: 1px solid rgba(0, 0, 0, 0.12);
                border-radius: 8px;
                transition: border-color 0.15s ease, box-shadow 0.15s ease;
            }}
            .rd-input:focus {{
                outline: none;
                border-color: #0b0b0b;
                box-shadow: 0 0 0 2px rgba(11, 11, 11, 0.08);
            }}
            .rd-pill-dark {{
                background: #0b0b0b;
                color: #ffffff;
                border-radius: 9999px;
                transition: background-color 0.14s cubic-bezier(.2,0,0,1), transform 0.12s cubic-bezier(.2,0,0,1);
            }}
            .rd-pill-dark:hover {{ background: #2f2f2f; }}
            .rd-pill-dark:active, .rd-pill-white:active, .rd-pill-soft:active {{ transform: scale(0.97); }}
            .rd-pill-soft {{
                background: var(--rd-pill);
                color: rgba(0, 0, 0, 0.62);
                border-radius: 9999px;
                transition: background-color 0.14s cubic-bezier(.2,0,0,1), color 0.14s ease, transform 0.12s cubic-bezier(.2,0,0,1);
            }}
            .rd-pill-soft:hover {{ background: var(--rd-pill-hover); color: #0b0b0b; }}
            .rd-pill-white {{
                background: #ffffff;
                color: #0b0b0b;
                border-radius: 9999px;
                box-shadow: 0 0 0 1px rgba(0,0,0,0.09), 0 1px 2px rgba(0,0,0,0.06);
                transition: box-shadow 0.14s cubic-bezier(.2,0,0,1), transform 0.12s cubic-bezier(.2,0,0,1), background-color 0.14s ease;
            }}
            .rd-pill-white:hover {{ background: #fafafa; box-shadow: 0 0 0 1px rgba(0,0,0,0.16), 0 2px 4px rgba(0,0,0,0.08); }}

            /* 統一將既有彈窗改為 recent.design 純白編輯式風格 */
            [id^="modal-"] {{ background: rgba(0, 0, 0, 0.28) !important; backdrop-filter: blur(4px) !important; }}
            [id^="modal-"] > div {{
                background: #ffffff !important;
                color: #0b0b0b !important;
                border: 1px solid rgba(0, 0, 0, 0.1) !important;
                border-radius: 14px !important;
                box-shadow: 0 20px 45px -12px rgba(0, 0, 0, 0.18) !important;
            }}
            [id^="modal-"] .text-white, [id^="modal-"] .text-gray-100, [id^="modal-"] .text-gray-200 {{ color: #0b0b0b !important; }}
            [id^="modal-"] .text-gray-300, [id^="modal-"] .text-gray-400 {{ color: rgba(0, 0, 0, 0.56) !important; }}
            [id^="modal-"] .bg-gray-900, [id^="modal-"] .bg-gray-950, [id^="modal-"] .bg-gray-950\/60, [id^="modal-"] .bg-gray-950\/80 {{
                background: #f7f7f8 !important;
                color: #0b0b0b !important;
            }}
            [id^="modal-"] .border-gray-700, [id^="modal-"] .border-gray-800 {{ border-color: rgba(0, 0, 0, 0.1) !important; }}
            [id^="modal-"] input, [id^="modal-"] select, [id^="modal-"] textarea {{
                background: #ffffff !important;
                color: #0b0b0b !important;
                border-color: rgba(0, 0, 0, 0.14) !important;
            }}
            [id^="modal-"] button.bg-indigo-600, [id^="modal-"] button.bg-emerald-600 {{
                background: #0b0b0b !important;
                color: #ffffff !important;
                border-radius: 9999px !important;
            }}
            [id^="modal-"] button.bg-gray-800 {{
                background: rgba(0, 0, 0, 0.06) !important;
                color: #0b0b0b !important;
                border-radius: 9999px !important;
            }}
        </style>
    </head>
    <body class="bg-white text-[#0b0b0b] min-h-screen">
        <div class="max-w-[1380px] mx-auto px-4 md:px-7 py-5 lg:py-7 flex gap-8">

            <!-- Fixed Left Editorial Sidebar (matching recent.design 220px rail) -->
            <aside class="hidden lg:flex lg:w-[220px] shrink-0 flex-col justify-between sticky top-7 h-[calc(100vh-56px)]">
                <div class="space-y-7">
                    <!-- Brand Emblem + Live Pill -->
                    <div class="flex items-center justify-between">
                        <div class="flex items-center gap-2.5">
                            <div class="w-7 h-7 rounded-[7px] bg-[#0b0b0b] text-white flex items-center justify-center font-bold text-[12px] tracking-tight">H</div>
                            <span class="text-[14px] font-semibold tracking-tight text-[#0b0b0b]">HQ Studio</span>
                        </div>
                        <span id="stat-scheduler" class="inline-flex items-center gap-1.5 text-[11px] font-medium px-2 py-0.5 rounded-full bg-black/[0.045] text-[#0b0b0b]">
                            <span class="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>
                            <span>運行中</span>
                        </span>
                    </div>

                    <!-- Nav Group 1: Workspace -->
                    <div class="space-y-1.5">
                        <div class="text-[11px] font-medium text-black/30 tracking-wide mb-2">Workspace</div>
                        <button id="side-nav-accounts" onclick="switchHqTab('accounts')" class="w-full flex items-center justify-between py-1 text-[13px] font-medium text-[#0b0b0b] transition">
                            <span>帳號矩陣工作台</span>
                            <span class="nav-dot w-1.5 h-1.5 rounded-full bg-[#0b0b0b]"></span>
                        </button>
                        <button id="side-nav-login" onclick="switchHqTab('login')" class="w-full flex items-center justify-between py-1 text-[13px] font-normal text-black/50 hover:text-[#0b0b0b] transition">
                            <span>固定 IP 登入與抓 Cookie</span>
                            <span class="nav-dot hidden w-1.5 h-1.5 rounded-full bg-[#0b0b0b]"></span>
                        </button>
                        <button id="side-nav-inbox" onclick="switchHqTab('inbox')" class="w-full flex items-center justify-between py-1 text-[13px] font-normal text-black/50 hover:text-[#0b0b0b] transition">
                            <span>統一客服收件匣</span>
                            <span class="nav-dot hidden w-1.5 h-1.5 rounded-full bg-[#0b0b0b]"></span>
                        </button>
                        <button id="side-nav-watch" onclick="switchHqTab('watch')" class="w-full flex items-center justify-between py-1 text-[13px] font-normal text-black/50 hover:text-[#0b0b0b] transition">
                            <span>官網變動監控</span>
                            <span class="nav-dot hidden w-1.5 h-1.5 rounded-full bg-[#0b0b0b]"></span>
                        </button>
                    </div>

                    <!-- Nav Group 2: Governance -->
                    <div class="space-y-1.5 pt-2 border-t border-black/[0.07]">
                        <div class="text-[11px] font-medium text-black/30 tracking-wide mb-2 mt-2">Governance</div>
                        <button onclick="openExceptionsModal()" class="w-full flex items-center justify-between py-1 text-[13px] text-black/50 hover:text-[#0b0b0b] transition">
                            <span>每日例外審查</span>
                            <span id="badge-exception-count" class="text-[11px] font-mono px-1.5 rounded-full bg-black/[0.06] text-[#0b0b0b]">0</span>
                        </button>
                        <button onclick="openRulesModal()" class="w-full flex items-center justify-between py-1 text-[13px] text-black/50 hover:text-[#0b0b0b] transition">
                            <span>篩選規則庫</span>
                        </button>
                        <button onclick="openAnalyticsModal()" class="w-full flex items-center justify-between py-1 text-[13px] text-black/50 hover:text-[#0b0b0b] transition">
                            <span>營運情報簡報</span>
                        </button>
                        <button onclick="openGlobalCookiesModal()" class="w-full flex items-center justify-between py-1 text-[13px] text-black/50 hover:text-[#0b0b0b] transition">
                            <span>爬蟲授權管理</span>
                        </button>
                        <button onclick="openGlobalSettingsModal()" class="w-full flex items-center justify-between py-1 text-[13px] text-black/50 hover:text-[#0b0b0b] transition">
                            <span>AI 大腦設定</span>
                        </button>
                    </div>
                </div>

                <!-- Sidebar Bottom Callout (matching recent.design footer CTA) -->
                <div class="pt-4 border-t border-black/[0.07] space-y-3">
                    <div class="rd-widget p-3 space-y-1">
                        <div class="text-[11px] text-black/45">台灣固定出口 IP</div>
                        <div id="side-proxy-label" class="text-[12px] font-mono font-medium text-[#0b0b0b] truncate">156.0.95.149:50100</div>
                    </div>
                    <button onclick="switchHqTab('login')" class="rd-pill-dark w-full h-8 text-[12px] font-medium">
                        前往固定 IP 登入
                    </button>
                    <p class="text-[11px] text-black/30 leading-snug">
                        IG · Threads · FB 三平台雲端自動化矩陣
                    </p>
                </div>
            </aside>

            <!-- Main Content Column -->
            <main class="flex-1 min-w-0 space-y-5">

            {hq_panels_html}

            <!-- 簡潔統計條 (Editorial Flat Widgets) -->
            <div class="grid grid-cols-3 gap-3">
                <div class="rd-widget px-4 py-3">
                    <span class="text-[11px] text-black/45 block">工作台總數</span>
                    <span id="stat-total" class="text-[18px] font-semibold font-mono text-[#0b0b0b] mt-0.5 block">0</span>
                </div>
                <div class="rd-widget px-4 py-3">
                    <span class="text-[11px] text-black/45 block">啟用中帳號</span>
                    <span id="stat-enabled" class="text-[18px] font-semibold font-mono text-emerald-700 mt-0.5 block">0</span>
                </div>
                <div class="rd-widget px-4 py-3">
                    <span class="text-[11px] text-black/45 block">AI 核心模型</span>
                    <span id="stat-model" class="text-[13px] font-mono font-semibold text-[#0b0b0b] mt-1.5 block truncate">--</span>
                </div>
            </div>

            <!-- =================== HQ Panel 1: 帳號工作台卡片列表 (Accounts Grid) =================== -->
            <div id="hq-panel-accounts" class="space-y-4">
                <div id="accounts-container" class="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <!-- 動態渲染卡片 -->
                    <div class="col-span-full text-center py-12 text-black/40">正在載入帳號工作台...</div>
                </div>
            </div>

            {hq_login_inbox_watch_html}

            </main>
        </div>

        <!-- =================== Modal 1: 新增 / 編輯帳號工作台 =================== -->
        <div id="modal-account" class="hidden fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-gray-700 w-full max-w-xl rounded-2xl p-6 shadow-2xl space-y-4 max-h-[90vh] overflow-y-auto">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <h3 id="modal-account-title" class="text-base font-bold text-white flex items-center gap-2">
                        <span>➕ 新增社群帳號工作台</span>
                    </h3>
                    <button onclick="closeAccountModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <form id="form-account" onsubmit="handleAccountFormSubmit(event)" class="space-y-4 text-xs">
                    <input type="hidden" id="acc-id" name="id" value="">

                    <div>
                        <label class="block text-gray-300 font-medium mb-1">帳號自訂名稱 / 代號（辨識用）*</label>
                        <input id="acc-name" name="name" required placeholder="例如：@my_threads_tw 或 FB遊戲粉絲團" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                    </div>

                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                            <label class="block text-gray-300 font-medium mb-1">🎯 目標發布社群 (Target Platform)*</label>
                            <select id="acc-target-platform" name="target_platform" onchange="handleTargetPlatformChange()" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                                <option value="Threads">🧵 Threads (台灣/全球高速擴散)</option>
                                <option value="Facebook">📘 Facebook (粉專/社團廣泛受眾)</option>
                            </select>
                        </div>
                        <div>
                            <label class="block text-gray-300 font-medium mb-1">📡 來源監控雷達（可複選多平台並行監控）*</label>
                            <div class="flex flex-wrap gap-2 pt-1">
                                <label class="flex items-center gap-1.5 bg-gray-950 border border-gray-800 px-2 py-1.5 rounded-lg cursor-pointer hover:border-gray-700">
                                    <input type="checkbox" name="source_platforms" value="巴哈姆特" id="src-baha" class="rounded bg-gray-900 border-gray-700 text-indigo-500">
                                    <span class="text-[11px]">巴哈姆特</span>
                                </label>
                                <label class="flex items-center gap-1.5 bg-gray-950 border border-gray-800 px-2 py-1.5 rounded-lg cursor-pointer hover:border-gray-700">
                                    <input type="checkbox" name="source_platforms" value="Reddit" id="src-reddit" class="rounded bg-gray-900 border-gray-700 text-indigo-500">
                                    <span class="text-[11px]">Reddit</span>
                                </label>
                                <label class="flex items-center gap-1.5 bg-gray-950 border border-gray-800 px-2 py-1.5 rounded-lg cursor-pointer hover:border-gray-700">
                                    <input type="checkbox" name="source_platforms" value="X" id="src-x" class="rounded bg-gray-900 border-gray-700 text-indigo-500">
                                    <span class="text-[11px]">𝕏 (Twitter)</span>
                                </label>
                                <label class="flex items-center gap-1.5 bg-gray-950 border border-gray-800 px-2 py-1.5 rounded-lg cursor-pointer hover:border-gray-700">
                                    <input type="checkbox" name="source_platforms" value="Twitch" id="src-twitch" class="rounded bg-gray-900 border-gray-700 text-indigo-500">
                                    <span class="text-[11px] text-purple-300">🟣 Twitch (短片)</span>
                                </label>
                                <label id="lbl-source-threads" class="hidden items-center gap-1.5 bg-gray-950 border border-gray-800 px-2 py-1.5 rounded-lg cursor-pointer hover:border-gray-700">
                                    <input type="checkbox" name="source_platforms" value="Threads" id="src-threads" class="rounded bg-gray-900 border-gray-700 text-indigo-500">
                                    <span class="text-[11px]">Threads</span>
                                </label>
                            </div>
                        </div>
                    </div>

                    <div>
                        <div class="flex items-center justify-between mb-1">
                            <label class="block text-gray-300 font-medium">🎯 獨立 Agent 成長策略與選材使命 (Prompt)*</label>
                            <span class="text-indigo-400 text-[10px]">✨ AI 依此標準在多平台候選文中評選最有料爆款</span>
                        </div>
                        <textarea id="acc-strategy" name="strategy_prompt" rows="2" placeholder="例如：目標是在該領域吸引最多粉絲關注，優先挑選最有料、最好笑的迷因圖文與即時情報，避開生硬的文字公告。" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-xs text-gray-100 focus:border-indigo-500 focus:outline-none"></textarea>
                    </div>

                    <div class="bg-gray-950/70 border border-gray-800 p-3 rounded-xl space-y-2.5">
                        <label class="block text-gray-300 font-medium">⏰ 24/7 自動排程巡航發布模式</label>
                        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
                            <label class="flex items-center gap-1.5 bg-gray-900 p-2 rounded-lg border border-gray-800 cursor-pointer text-gray-300">
                                <input type="radio" name="schedule_type" value="fixed_times" id="sched-fixed" onchange="updateScheduleFields()" class="text-indigo-500">
                                <span>黃金時段定點</span>
                            </label>
                            <label class="flex items-center gap-1.5 bg-gray-900 p-2 rounded-lg border border-gray-800 cursor-pointer text-gray-300">
                                <input type="radio" name="schedule_type" value="interval" id="sched-interval" onchange="updateScheduleFields()" class="text-indigo-500" checked>
                                <span>固定週期巡航</span>
                            </label>
                            <label class="flex items-center gap-1.5 bg-gray-900 p-2 rounded-lg border border-gray-800 cursor-pointer text-gray-300">
                                <input type="radio" name="schedule_type" value="manual" id="sched-manual" onchange="updateScheduleFields()" class="text-indigo-500">
                                <span>僅手動點火</span>
                            </label>
                        </div>
                        <div id="sched-fixed-box" class="hidden">
                            <label class="text-[11px] text-gray-400 block mb-1">每日發布時間點 (逗號分隔，24小時制)：</label>
                            <input id="acc-fixed-times" name="fixed_times" value="12:30, 18:30, 22:00" placeholder="例如：12:30, 18:30, 22:00" class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs font-mono text-gray-200">
                        </div>
                        <div id="sched-interval-box">
                            <label class="text-[11px] text-gray-400 block mb-1">巡航間隔時間 (分鐘)：</label>
                            <input type="number" id="acc-interval-minutes" name="interval_minutes" value="180" min="30" class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs font-mono text-gray-200">
                        </div>
                    </div>

                    <!-- 破裂級爆款自主插隊設定 -->
                    <div class="bg-amber-950/20 border border-amber-900/40 p-3 rounded-xl space-y-2.5">
                        <div class="flex items-center justify-between">
                            <label class="flex items-center gap-2 cursor-pointer">
                                <input type="checkbox" id="acc-enable-fast-track" name="enable_fast_track" class="rounded bg-gray-950 border-gray-700 text-amber-500 focus:ring-0" checked>
                                <span class="text-xs font-bold text-amber-300">🚨 破裂級爆款自主插隊 (搶吃第一波流量紅利)</span>
                            </label>
                            <span class="text-[10px] text-amber-400/80">打破常規排程提前點火</span>
                        </div>
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                            <div>
                                <label class="block text-gray-400 text-[11px] mb-1">觸發爆款門檻 (讚數 / Likes)*</label>
                                <input type="number" id="acc-fast-track-min-upvotes" name="fast_track_min_upvotes" value="300" class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs font-mono text-gray-200">
                            </div>
                            <div>
                                <label class="block text-gray-400 text-[11px] mb-1">最低安全冷卻間隔 (防封號保護)*</label>
                                <div class="flex items-center gap-1.5">
                                    <input type="number" id="acc-cooldown-minutes" name="cooldown_minutes" value="45" min="15" class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs font-mono text-gray-200">
                                    <span class="text-xs text-gray-400 whitespace-nowrap">分鐘</span>
                                </div>
                            </div>
                        </div>
                    </div>

                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                            <label class="block text-gray-300 font-medium mb-1">⏱️ 發現時效模式 (Discovery Latency)*</label>
                            <select id="acc-discovery-mode" name="discovery_mode" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                                <option value="rising">⚡ 剛爆發潛力榜 (Rising - 發現時間最短，約 1~2 小時)</option>
                                <option value="hot">🔥 成熟熱門榜 (Hot - 經典高讚熱門)</option>
                            </select>
                        </div>
                        <div>
                            <label class="block text-gray-300 font-medium mb-1">目標地區與語言 (受眾)*</label>
                            <select id="acc-region" name="target_region" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                                <!-- 動態填入地區 -->
                            </select>
                        </div>
                    </div>

                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                            <label class="block text-gray-300 font-medium mb-1">特定遊戲名稱 (專有名詞對齊)*</label>
                            <input id="acc-game" name="game_name" required placeholder="例如：Monster Hunter Wilds / 原神" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                        </div>
                        <div>
                            <label class="block text-gray-300 font-medium mb-1">監控板塊 / 關鍵字 (Subreddit)*</label>
                            <input id="acc-subreddit" name="subreddit" required placeholder="例如：MonsterHunter" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                        </div>
                    </div>

                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                            <label class="block text-gray-300 font-medium mb-1">最低熱門讚數 (Min Likes/Upvotes)*</label>
                            <input type="number" id="acc-upvotes" name="min_upvotes" required value="100" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                        </div>
                        <div>
                            <div class="flex items-center justify-between mb-1">
                                <label class="block text-gray-300 font-medium">🏷️ 爆款主題標籤 (Hashtags)</label>
                                <span class="text-indigo-400 text-[10px]">✨ 提升演算法推播</span>
                            </div>
                            <input id="acc-tags" name="custom_tags" placeholder="例如：#魔物獵人旅人 (留空AI自動生成)" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none">
                        </div>
                    </div>

                    <div>
                        <div class="flex items-center justify-between mb-1">
                            <label id="label-session-cookie" class="text-gray-300 font-medium">🎯 該帳號專屬【發布貼文】Cookie Session (JSON)</label>
                            <div class="flex items-center gap-2">
                                <span id="hint-session-tool" class="text-gray-500 text-[10px]">支援 Cookie-Editor 陣列或 Playwright 格式</span>
                                <button type="button" onclick="pasteToElement('acc-session')" class="text-[10px] bg-indigo-900/60 hover:bg-indigo-700 text-indigo-200 px-2 py-0.5 rounded border border-indigo-500/40 transition">📋 一鍵從剪貼簿貼上</button>
                            </div>
                        </div>
                        <textarea id="acc-session" name="session_data" rows="3" placeholder='貼上 Cookie-Editor 匯出的 JSON 陣列 [...] 或 Playwright 格式 {{"cookies": [...]}}' class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2 text-xs font-mono text-gray-300 focus:border-amber-500 focus:outline-none"></textarea>
                    </div>

                    <div class="flex items-center gap-2 pt-1">
                        <input type="checkbox" id="acc-enabled" name="enabled" class="rounded bg-gray-950 border-gray-700 text-indigo-600 focus:ring-0" checked>
                        <label for="acc-enabled" class="text-gray-300 cursor-pointer">立即啟用此帳號工作台</label>
                    </div>

                    <div class="flex justify-end gap-2 pt-3 border-t border-gray-800">
                        <button type="button" onclick="closeAccountModal()" class="px-4 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium">取消</button>
                        <button type="submit" class="px-5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white font-bold shadow-lg shadow-indigo-600/30">儲存工作台</button>
                    </div>
                </form>
            </div>
        </div>

        <!-- =================== Modal 2: AI 中轉大腦設定 =================== -->
        <div id="modal-global-settings" class="hidden fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-gray-700 w-full max-w-lg rounded-2xl p-6 shadow-2xl space-y-4">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <h3 class="text-base font-bold text-white flex items-center gap-2">
                        <span>🧠 全域 AI 中轉站大腦設定</span>
                    </h3>
                    <button onclick="closeGlobalSettingsModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <form onsubmit="handleGlobalSettingsSubmit(event)" class="space-y-4 text-xs">
                    <div>
                        <label class="block text-gray-300 font-medium mb-1">中轉站 Base URL (Endpoint)*</label>
                        <input id="global-base-url" required placeholder="https://api.your-relay.com/v1" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm font-mono text-gray-100 focus:border-purple-500 focus:outline-none">
                    </div>

                    <div>
                        <label class="block text-gray-300 font-medium mb-1">中轉站 API Key (密鑰)*</label>
                        <input type="password" id="global-api-key" placeholder="sk-..." class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm font-mono text-gray-100 focus:border-purple-500 focus:outline-none">
                    </div>

                    <div>
                        <label class="block text-gray-300 font-medium mb-1">模型代號 (Model Name)*</label>
                        <input id="global-model" required placeholder="gemini-2.5-flash" class="w-full bg-gray-950 border border-gray-700 rounded-lg p-2.5 text-sm font-mono text-gray-100 focus:border-purple-500 focus:outline-none">
                        <p class="text-[11px] text-gray-500 mt-1">支援 gemini-2.5-flash / gemini-3.8-flash / gpt-4o-mini 等相容模型</p>
                    </div>

                    <div class="flex justify-end gap-2 pt-3 border-t border-gray-800">
                        <button type="button" onclick="closeGlobalSettingsModal()" class="px-4 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium">取消</button>
                        <button type="submit" class="px-5 py-2 rounded-lg bg-purple-600 hover:bg-purple-500 text-white font-bold shadow-lg shadow-purple-600/30">儲存 AI 設定</button>
                    </div>
                </form>
            </div>
        </div>

        <!-- =================== Modal 3: 全局來源爬蟲 Cookie 管理 =================== -->
        <div id="modal-global-cookies" class="hidden fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-gray-700 w-full max-w-2xl rounded-2xl p-6 shadow-2xl space-y-5 max-h-[90vh] overflow-y-auto">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <h3 class="text-base font-bold text-white flex items-center gap-2">
                        <span>🔑 全局來源爬蟲 Cookie 管理 (X / FB 爬文)</span>
                    </h3>
                    <button onclick="closeGlobalCookiesModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <div class="bg-blue-950/40 border border-blue-900/50 p-3 rounded-xl text-xs text-blue-200 leading-relaxed">
                    💡 <strong>爬蟲 Cookie 分流機制</strong>：
                    當工作台需要從 <strong>X (Twitter)</strong> 或 <strong>Facebook (社團/粉專)</strong> 爬取即時爆文時，使用此處設定的憑證。<br>
                    支援 <strong>Cookie-Editor 匯出的 JSON 陣列</strong> (<code>[...]</code>) 或 Playwright 格式，系統將<strong>自動識別轉換</strong>！
                </div>

                <!-- X (Twitter) 爬蟲 Cookie -->
                <div class="bg-gray-950/80 border border-gray-800 p-4 rounded-xl space-y-3">
                    <div class="flex items-center justify-between">
                        <div class="flex items-center gap-2">
                            <span class="text-sm font-bold text-sky-400 flex items-center gap-1.5">
                                <span>𝕏</span> X (Twitter) 爬蟲 Cookie
                            </span>
                            <span id="badge-x-cookie-status" class="text-[10px] px-2 py-0.5 rounded-full bg-gray-800 text-gray-400 border border-gray-700">檢測中...</span>
                        </div>
                        <button type="button" onclick="pasteToElement('global-x-cookie')" class="text-xs bg-sky-950/80 hover:bg-sky-800 text-sky-300 px-2.5 py-1 rounded-lg border border-sky-700/50 transition">📋 一鍵從剪貼簿貼上</button>
                    </div>
                    <textarea id="global-x-cookie" rows="3" placeholder='在此貼上 X 的 Cookie（Cookie-Editor JSON 陣列或 Playwright 格式）...' class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-xs font-mono text-gray-300 focus:border-sky-500 focus:outline-none"></textarea>
                    <div class="flex justify-end">
                        <button type="button" onclick="saveGlobalCookie('x')" class="px-4 py-1.5 bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold rounded-lg transition shadow-md shadow-sky-900/30">💾 儲存 X 爬蟲 Cookie</button>
                    </div>
                </div>

                <!-- Facebook 爬文專用 Cookie -->
                <div class="bg-gray-950/80 border border-gray-800 p-4 rounded-xl space-y-3">
                    <div class="flex items-center justify-between">
                        <div class="flex items-center gap-2">
                            <span class="text-sm font-bold text-blue-400 flex items-center gap-1.5">
                                <span>📘</span> Facebook 爬文專用 Cookie
                            </span>
                            <span id="badge-fb-cookie-status" class="text-[10px] px-2 py-0.5 rounded-full bg-gray-800 text-gray-400 border border-gray-700">檢測中...</span>
                        </div>
                        <button type="button" onclick="pasteToElement('global-fb-scraper-cookie')" class="text-xs bg-blue-950/80 hover:bg-blue-800 text-blue-300 px-2.5 py-1 rounded-lg border border-blue-700/50 transition">📋 一鍵從剪貼簿貼上</button>
                    </div>
                    <p class="text-[11px] text-gray-500">
                        🛡️ 建議使用專門用來看文/爬文的 Facebook 小號 Cookie，與主要發文的 Facebook 帳號徹底分流，確保發文主號安全。
                    </p>
                    <textarea id="global-fb-scraper-cookie" rows="3" placeholder='在此貼上 Facebook 爬文小號的 Cookie...' class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2.5 text-xs font-mono text-gray-300 focus:border-blue-500 focus:outline-none"></textarea>
                    <div class="flex justify-end">
                        <button type="button" onclick="saveGlobalCookie('facebook_scraper')" class="px-4 py-1.5 bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold rounded-lg transition shadow-md shadow-blue-900/30">💾 儲存 FB 爬文 Cookie</button>
                    </div>
                </div>

                <div class="flex justify-end pt-2 border-t border-gray-800">
                    <button type="button" onclick="closeGlobalCookiesModal()" class="px-5 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium text-xs">關閉視窗</button>
                </div>
            </div>
        </div>

        <!-- =================== Modal 4: 矩陣營運情報與 AI 決策簡報 =================== -->
        <div id="modal-analytics" class="hidden fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-gray-700 w-full max-w-4xl rounded-2xl p-6 shadow-2xl space-y-5 max-h-[90vh] overflow-y-auto">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <h3 class="text-base font-bold text-white flex items-center gap-2">
                        <span>📊 跨社群矩陣營運情報與 AI 決策簡報</span>
                    </h3>
                    <button onclick="closeAnalyticsModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <!-- 關鍵指標卡片 -->
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div class="bg-gray-950/80 border border-gray-800 p-3.5 rounded-xl">
                        <span class="text-[11px] text-gray-400 block">全矩陣搬運總篇數</span>
                        <span id="analytics-total-posts" class="text-2xl font-bold text-white mt-1 block">0</span>
                    </div>
                    <div class="bg-gray-950/80 border border-amber-900/40 p-3.5 rounded-xl">
                        <span class="text-[11px] text-amber-300 block">🚨 破裂爆款自主插隊</span>
                        <span id="analytics-fast-track-count" class="text-2xl font-bold text-amber-400 mt-1 block">0</span>
                    </div>
                    <div class="bg-gray-950/80 border border-gray-800 p-3.5 rounded-xl">
                        <span class="text-[11px] text-gray-400 block">情報來源分佈</span>
                        <div id="analytics-sources-breakdown" class="flex flex-wrap gap-1 mt-1.5 text-[11px]">--</div>
                    </div>
                    <div class="bg-gray-950/80 border border-gray-800 p-3.5 rounded-xl">
                        <span class="text-[11px] text-gray-400 block">24H 活躍時段</span>
                        <span id="analytics-peak-hour" class="text-xs font-mono font-bold text-indigo-300 mt-2 block">統計中...</span>
                    </div>
                </div>

                <!-- AI 選材決策與發布紀錄明細 -->
                <div class="space-y-2.5">
                    <div class="flex items-center justify-between">
                        <h4 class="text-xs font-bold text-gray-300 flex items-center gap-1.5">
                            <span>🧠 最近 AI 選材與發布決策紀錄 (最新 20 筆)</span>
                        </h4>
                        <span class="text-[10px] text-gray-500">透明回溯 AI 評選理由與各來源熱度</span>
                    </div>

                    <div class="overflow-x-auto rounded-xl border border-gray-800">
                        <table class="w-full text-left text-xs">
                            <thead class="bg-gray-950 text-gray-400 text-[11px] border-b border-gray-800">
                                <tr>
                                    <th class="p-2.5 font-medium">時間</th>
                                    <th class="p-2.5 font-medium">帳號工作台</th>
                                    <th class="p-2.5 font-medium">來源平台</th>
                                    <th class="p-2.5 font-medium">候選貼文標題 / 讚數</th>
                                    <th class="p-2.5 font-medium">發布模式</th>
                                    <th class="p-2.5 font-medium">🎯 AI 選材決策理由</th>
                                </tr>
                            </thead>
                            <tbody id="analytics-table-body" class="divide-y divide-gray-800 text-gray-300 text-[11px]">
                                <tr>
                                    <td colspan="6" class="p-6 text-center text-gray-500">尚無營運數據記錄</td>
                                </tr>
                            </tbody>
                        </table>
                    </div>
                </div>

                <div class="flex justify-end pt-2 border-t border-gray-800">
                    <button type="button" onclick="closeAnalyticsModal()" class="px-5 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium text-xs">關閉情報簡報</button>
                </div>
            </div>
        </div>

        <!-- =================== Modal 5: 未來重大事件日曆與戰役模式 =================== -->
        <div id="modal-milestones" class="hidden fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-gray-700 w-full max-w-3xl rounded-2xl p-6 shadow-2xl space-y-5 max-h-[90vh] overflow-y-auto">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <div class="flex items-center gap-2">
                        <span class="text-xl">📅</span>
                        <div>
                            <h3 id="milestones-modal-acc-title" class="text-base font-bold text-white flex items-center gap-2">
                                <span>作戰行事曆與重大事件 (Milestones)</span>
                            </h3>
                            <p class="text-[11px] text-gray-400">超前佈署重大發售日、測試、更新；AI 依據倒數天數自主切換「預熱 $\to$ 引爆 $\to$ 餘波」選材策略</p>
                        </div>
                    </div>
                    <button onclick="closeMilestonesModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <!-- 當前活躍戰役狀態 Banner -->
                <div id="milestones-active-banner" class="p-3.5 rounded-xl border flex items-center justify-between text-xs">
                    <!-- 動態渲染 -->
                </div>

                <!-- 已安排的重大事件清單 -->
                <div class="space-y-3">
                    <div class="flex items-center justify-between">
                        <h4 class="text-xs font-bold text-gray-200 flex items-center gap-1.5">
                            <span>🎯 現有戰役事件清單</span>
                        </h4>
                        <span class="text-[10px] text-gray-500">按目標日期排序</span>
                    </div>
                    <div id="milestones-list-container" class="space-y-2">
                        <!-- 動態渲染事件卡片 -->
                    </div>
                </div>

                <!-- AI 自動探測到的未來大事候選 (一葉知秋) -->
                <div id="milestones-discovered-box" class="space-y-2.5 pt-2 border-t border-gray-800/80">
                    <div class="flex items-center justify-between">
                        <h4 class="text-xs font-bold text-purple-300 flex items-center gap-1.5">
                            <span>✨ AI 貼文雷達探測到之未來大事線索 (一葉知秋)</span>
                        </h4>
                        <span class="text-[10px] text-purple-400/80">自動從 X / Reddit / 媒體推文中嗅探到的時間點</span>
                    </div>
                    <div id="milestones-discovered-container" class="space-y-2">
                        <div class="text-xs text-gray-500 p-3 bg-gray-950/60 rounded-xl border border-gray-800 text-center">
                            目前尚未探測到新的未確認事件線索。當來源雷達抓到包含發售日/公測日爆文時將自動在此推薦！
                        </div>
                    </div>
                </div>

                <!-- 新增重大事件表單 -->
                <div class="bg-gray-950/80 border border-gray-800 p-4 rounded-xl space-y-3 text-xs">
                    <h4 class="font-bold text-white flex items-center gap-1.5">
                        <span>➕ 手動加入未來重大事件 (如 GTA6 上市 / DLC 公開測試)</span>
                    </h4>
                    <form id="form-new-milestone" onsubmit="handleNewMilestoneSubmit(event)" class="space-y-3">
                        <input type="hidden" id="mile-acc-id" value="">
                        <div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                            <div class="sm:col-span-2">
                                <label class="block text-gray-400 text-[11px] mb-1">事件名稱 / 旗艦大作主題*</label>
                                <input id="mile-title" required placeholder="例如：《GTA 6》PS平台預載與全球上市" class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs text-gray-100 focus:border-amber-500 focus:outline-none">
                            </div>
                            <div>
                                <label class="block text-gray-400 text-[11px] mb-1">目標發生日期 (YYYY-MM-DD)*</label>
                                <input type="date" id="mile-target-date" required class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs text-gray-100 focus:border-amber-500 focus:outline-none">
                            </div>
                        </div>
                        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                            <div>
                                <label class="block text-gray-400 text-[11px] mb-1">關聯關鍵字 (逗號分隔)</label>
                                <input id="mile-keywords" placeholder="例如：GTA, GTA6, Rockstar, PlayStation" class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs text-gray-100 focus:border-amber-500 focus:outline-none">
                            </div>
                            <div>
                                <label class="block text-gray-400 text-[11px] mb-1">事件備註 / 期望流量方向</label>
                                <input id="mile-notes" placeholder="例如：全球矚目超級大作，提前一週瘋狂搬運規格與捏臉" class="w-full bg-gray-900 border border-gray-700 rounded-lg p-2 text-xs text-gray-100 focus:border-amber-500 focus:outline-none">
                            </div>
                        </div>
                        <div class="flex justify-end pt-1">
                            <button type="submit" class="bg-gradient-to-r from-amber-600 to-orange-600 hover:from-amber-500 hover:to-orange-500 text-white font-bold px-4 py-2 rounded-xl text-xs transition shadow-md shadow-amber-900/30">
                                📌 儲存並加入戰役行事曆
                            </button>
                        </div>
                    </form>
                </div>

                <div class="flex justify-end pt-2 border-t border-gray-800">
                    <button type="button" onclick="closeMilestonesModal()" class="px-5 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium text-xs">關閉視窗</button>
                </div>
            </div>
        </div>

        <!-- =================== Modal 6: Threads Bio 與每週成效覆盤 =================== -->
        <div id="modal-persona-reflection" class="hidden fixed inset-0 bg-black/75 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-purple-800/60 w-full max-w-3xl rounded-2xl p-6 shadow-2xl space-y-5 max-h-[90vh] overflow-y-auto">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <div class="flex items-center gap-2.5">
                        <span class="text-xl">🧬</span>
                        <h3 id="persona-modal-title" class="text-sm font-bold text-white">
                            <span>Threads Bio 與每週成效覆盤</span>
                        </h3>
                    </div>
                    <button onclick="closePersonaModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <!-- 分頁切換 -->
                <div class="flex border-b border-gray-800 text-xs gap-6 font-bold">
                    <button id="tab-btn-bio" onclick="switchPersonaTab('bio')" class="pb-2.5 text-purple-400 border-b-2 border-purple-500 transition">
                        <span>💬 帳號 Bio (個人簡介) 管理</span>
                    </button>
                    <button id="tab-btn-reflection" onclick="switchPersonaTab('reflection')" class="pb-2.5 text-gray-400 hover:text-gray-200 transition">
                        <span>📊 每週成效覆盤與方針</span>
                    </button>
                </div>

                <!-- TAB 1: 帳號 Bio (個人簡介) 管理 -->
                <div id="tab-content-bio" class="space-y-4 text-xs">
                    <div class="space-y-2">
                        <div class="flex items-center justify-between">
                            <span class="font-bold text-gray-200">當前 Bio 內容 (可直接手動編輯修改)：</span>
                            <div class="flex items-center gap-2">
                                <button type="button" onclick="generatePersonaBio()" class="bg-purple-600 hover:bg-purple-500 text-white font-bold px-3 py-1.5 rounded-lg transition text-[11px] flex items-center gap-1 shadow-sm">
                                    <span>✨ AI 依戰役節奏重新生成</span>
                                </button>
                                <button type="button" onclick="syncBioToThreads()" id="btn-sync-bio" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3 py-1.5 rounded-lg transition text-[11px] flex items-center gap-1 shadow-sm">
                                    <span>🚀 儲存並同步至 Threads</span>
                                </button>
                            </div>
                        </div>

                        <textarea id="persona-live-bio" rows="4" placeholder="在此直接輸入或點擊 AI 生成 Bio..." class="w-full bg-gray-950 border border-gray-700 rounded-xl p-3 text-xs text-gray-100 font-sans leading-relaxed focus:border-purple-500 focus:outline-none"></textarea>
                    </div>

                    <!-- 每日自動更新排程設定 -->
                    <div class="bg-gray-950/80 border border-gray-800 p-3.5 rounded-xl flex flex-wrap items-center justify-between gap-3">
                        <div class="flex items-center gap-2.5">
                            <input type="checkbox" id="chk-bio-auto-update" class="w-4 h-4 rounded bg-gray-900 border-gray-700 text-purple-600 focus:ring-0">
                            <label for="chk-bio-auto-update" class="font-medium text-gray-200 cursor-pointer">
                                每日固定時間由 AI 自動推演並同步更新 Bio (隨重大戰役動態倒數)
                            </label>
                        </div>
                        <div class="flex items-center gap-2">
                            <span class="text-gray-400">每日更新時間：</span>
                            <input type="time" id="input-bio-update-time" value="09:00" class="bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1 text-xs text-purple-300 font-mono focus:border-purple-500 focus:outline-none">
                            <button type="button" onclick="saveBioScheduleSettings()" class="bg-gray-800 hover:bg-gray-700 text-gray-200 px-3 py-1 rounded-lg text-xs font-semibold border border-gray-700 transition">
                                儲存排程
                            </button>
                        </div>
                    </div>
                </div>

                <!-- TAB 2: 每週成效覆盤 (Weekly Reflection) -->
                <div id="tab-content-reflection" class="hidden space-y-4 text-xs">
                    <div class="flex items-center justify-between bg-gray-950/80 border border-gray-800 p-3.5 rounded-xl">
                        <div>
                            <span class="font-bold text-white block">觸發 AI 深度每週覆盤</span>
                            <span class="text-[11px] text-gray-400">分析真實發布成效，提煉下週具體選材方針</span>
                        </div>
                        <button type="button" onclick="runWeeklyReflection()" id="btn-run-reflection" class="bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white font-bold px-4 py-2 rounded-xl text-xs transition shadow-md flex items-center gap-1.5 whitespace-nowrap">
                            <span>🧠 立即執行 AI 週覆盤</span>
                        </button>
                    </div>

                    <!-- 歷史覆盤反思筆記列表 -->
                    <div class="space-y-2">
                        <h4 class="font-bold text-gray-300">📝 營運覆盤歷史記錄</h4>
                        <div id="reflection-logs-container" class="space-y-3">
                            <!-- 動態渲染覆盤筆記卡片 -->
                        </div>
                    </div>
                </div>

                <div class="flex justify-end pt-2 border-t border-gray-800">
                    <button type="button" onclick="closePersonaModal()" class="px-5 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium text-xs">關閉視窗</button>
                </div>
            </div>
        </div>

        <!-- =================== Modal 7: 每日例外審查工作台 (燈塔二 Option A) =================== -->
        <div id="modal-exceptions" class="hidden fixed inset-0 bg-black/80 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-rose-800/60 w-full max-w-4xl rounded-2xl p-6 shadow-2xl space-y-5 max-h-[90vh] overflow-y-auto">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <div class="flex items-center gap-2.5">
                        <span class="text-xl">🚩</span>
                        <div>
                            <h3 class="text-sm font-bold text-white flex items-center gap-2">
                                <span>每日例外審查工作台 (燈塔二 Option A)</span>
                            </h3>
                            <span class="text-[11px] text-gray-400 block mt-0.5">
                                呈現在地化搬運前觸發邊界條件之候選貼文 ‧ 圖片可點擊放大檢視 ‧ 審查結果可轉化為規則
                            </span>
                        </div>
                    </div>
                    <button onclick="closeExceptionsModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <!-- 待審查列表容器 -->
                <div id="exceptions-list-container" class="space-y-4">
                    <div class="text-center py-8 text-gray-500 text-xs">正在載入待審查例外...</div>
                </div>

                <div class="flex justify-between items-center pt-3 border-t border-gray-800">
                    <span class="text-[11px] text-gray-400">💡 提示：點擊「📋 複製對接摘要」，可直接將該篇特徵複製並在對話中與 AI 討論建立新規則。</span>
                    <button type="button" onclick="closeExceptionsModal()" class="px-5 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium text-xs">關閉視窗</button>
                </div>
            </div>
        </div>

        <!-- =================== Modal 8: 內容篩選規則庫 (燈塔二) =================== -->
        <div id="modal-rules" class="hidden fixed inset-0 bg-black/80 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <div class="bg-gray-900 border border-purple-800/60 w-full max-w-3xl rounded-2xl p-6 shadow-2xl space-y-5 max-h-[90vh] overflow-y-auto">
                <div class="flex items-center justify-between border-b border-gray-800 pb-3">
                    <div class="flex items-center gap-2.5">
                        <span class="text-xl">📜</span>
                        <div>
                            <h3 class="text-sm font-bold text-white flex items-center gap-2">
                                <span>內容篩選規則庫 (rules.json - 燈塔二)</span>
                            </h3>
                            <span class="text-[11px] text-gray-400 block mt-0.5">
                                可追溯、可修改、可回退的篩選準則 ‧ 由你與 AI 共同對接累積
                            </span>
                        </div>
                    </div>
                    <button onclick="closeRulesModal()" class="text-gray-400 hover:text-white text-lg font-mono">&times;</button>
                </div>

                <div id="rules-list-container" class="space-y-3">
                    <!-- 動態渲染規則列表 -->
                </div>

                <div class="flex justify-end pt-3 border-t border-gray-800">
                    <button type="button" onclick="closeRulesModal()" class="px-5 py-2 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300 font-medium text-xs">關閉視窗</button>
                </div>
            </div>
        </div>

        <!-- 圖片放大預覽視窗 (Image Zoom) -->
        <div id="modal-image-zoom" onclick="closeImageZoom()" class="hidden fixed inset-0 bg-black/90 backdrop-blur-md z-[100] flex items-center justify-center p-4 cursor-zoom-out">
            <img id="zoom-img-element" src="" class="max-w-[90vw] max-h-[90vh] rounded-xl shadow-2xl object-contain border border-gray-700">
        </div>

        <script>
            const AVAILABLE_REGIONS = {regions_json};
            let currentData = null;
            let activePolling = null;

            // 初始化與輪詢
            async function fetchDashboardData() {{
                try {{
                    const res = await fetch('/api/data');
                    currentData = await res.json();
                    renderDashboard(currentData);
                }} catch (e) {{
                    console.error("資料載入失敗:", e);
                }}
            }}

            function renderDashboard(data) {{
                const accounts = data.accounts || [];
                const global = data.global_settings || {{}};

                // 更新頂部指標
                if (document.getElementById('stat-total')) document.getElementById('stat-total').innerText = accounts.length;
                if (document.getElementById('stat-enabled')) document.getElementById('stat-enabled').innerText = accounts.filter(a => a.enabled).length;
                if (document.getElementById('stat-model')) document.getElementById('stat-model').innerText = global.AI_MODEL || '未設定';
                if (document.getElementById('stat-relay')) document.getElementById('stat-relay').innerText = global.AI_BASE_URL ? (new URL(global.AI_BASE_URL)).hostname : '未設定';

                // 更新卡片列表
                const container = document.getElementById('accounts-container');
                if (accounts.length === 0) {{
                    container.innerHTML = `
                        <div class="col-span-full bg-gray-900 border border-gray-800 rounded-2xl p-12 text-center space-y-3">
                            <span class="text-4xl block">🏢</span>
                            <h3 class="text-base font-bold text-gray-200">目前尚無任何社群帳號工作台</h3>
                            <p class="text-xs text-gray-400">點擊上方「➕ 新增社群帳號工作台」，輸入帳號 Cookie 即可立刻建立專屬發文工作台！</p>
                            <button onclick="openAddAccountModal()" class="bg-indigo-600 hover:bg-indigo-500 text-white px-4 py-2 rounded-xl text-xs font-bold transition">
                                立即建立第一個工作台
                            </button>
                        </div>
                    `;
                    return;
                }}

                container.innerHTML = accounts.map(acc => renderAccountCard(acc)).join('');
            }}

            function renderAccountCard(acc) {{
                const isRunning = acc.status && acc.status.state === 'RUNNING';
                const isFailed = acc.status && (acc.status.state === 'FAILED' || acc.status.state === 'ERROR');
                const isSuccess = acc.status && acc.status.state === 'SUCCESS';
                const hasSession = acc.has_session;
                const platLow = (acc.target_platform || 'Threads').toLowerCase();
                const isFacebook = platLow === 'facebook';
                const isInstagram = platLow === 'instagram';

                let stateBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-black/[0.05] text-black/55">待命中</span>`;
                if (isRunning) {{
                    stateBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-black text-white animate-pulse">執行中</span>`;
                }} else if (isSuccess) {{
                    stateBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200">運行正常</span>`;
                }} else if (isFailed) {{
                    stateBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200">需注意</span>`;
                }}

                const sessionBadge = isInstagram
                    ? `<span class="text-[11px] px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200">Graph API 已連接</span>`
                    : (hasSession
                        ? `<span class="text-[11px] px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-800 border border-emerald-200">Cookie 就緒</span>`
                        : `<button onclick="switchHqTab('login')" class="text-[11px] px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100 transition">前往固定 IP 登入 ↗</button>`);

                let platformBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-black/[0.05] text-[#0b0b0b] font-medium">Threads</span>`;
                let emblemBg = 'bg-[#0b0b0b] text-white';
                let emblemLabel = 'Th';
                if (isFacebook) {{
                    platformBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200 font-medium">Facebook</span>`;
                    emblemBg = 'bg-[#1877F2] text-white';
                    emblemLabel = 'fb';
                }} else if (isInstagram) {{
                    platformBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-pink-50 text-pink-700 border border-pink-200 font-medium">Instagram</span>`;
                    emblemBg = 'bg-gradient-to-tr from-amber-500 via-pink-500 to-purple-600 text-white';
                    emblemLabel = 'IG';
                }}

                let sourceList = acc.source_platforms || (acc.source_platform ? [acc.source_platform] : []);
                if (isInstagram) sourceList = ['products.json 賣場型錄'];
                else if (isFacebook && acc.commerce_mode) sourceList = [(acc.target_fb_groups || []).length + ' 個指定社團'];
                const sourcesBadge = sourceList.slice(0, 3).map(s => `<span class="text-[11px] px-2 py-0.5 rounded-full bg-black/[0.045] text-black/65">${{escapeHtml(s)}}</span>`).join(' ');

                let scheduleBadge = '';
                if (acc.schedule_type === 'manual') {{
                    scheduleBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-black/[0.045] text-black/55">手動觸發</span>`;
                }} else if (acc.next_run) {{
                    const diffMs = new Date(acc.next_run.replace(/-/g, '/')) - new Date();
                    const diffMins = Math.round(diffMs / 60000);
                    const timePart = acc.next_run.split(' ')[1] || acc.next_run;
                    const countdownDesc = diffMins > 0 ? `${{diffMins}}m 後` : '排程待發';
                    scheduleBadge = `<span class="text-[11px] px-2 py-0.5 rounded-full bg-black/[0.045] text-black/65 font-mono">下次 ${{timePart}} (${{countdownDesc}})</span>`;
                }}

                const topicLabel = isInstagram ? '官方賣場模式' : (isFacebook ? 'FB 三社團商務矩陣' : (acc.game_name || 'Threads 主題'));
                let sourceDetail = '全自動排程中';
                if (isInstagram) {{
                    sourceDetail = '圖文自動排版 ＋ 留言/私訊秒回';
                }} else if (isFacebook) {{
                    sourceDetail = `每日 ${{(acc.target_fb_groups || []).length || 3}} 社團輪發 ＋ 留言下簡回`;
                }} else if (acc.curated_only && acc.curated_sources) {{
                    const xh = (acc.curated_sources.x_handles || []).map(h => '@' + h);
                    const bh = (acc.curated_sources.bahamut_boards || []).map(b => '巴哈#' + b);
                    const fb = (acc.curated_sources.fb_targets || []).length ? ['FB精選社團'] : [];
                    sourceDetail = xh.concat(bh).concat(fb).join(' · ') || '精選白名單模式';
                }} else {{
                    sourceDetail = `${{acc.subreddit || acc.game_name || '--'}} (≥${{acc.min_upvotes || 0}}讚)`;
                }}

                return `
                    <div class="rd-card p-5 space-y-4 ${{isFailed ? 'border-rose-300' : ''}}">
                        <!-- 卡片頂部 -->
                        <div class="flex items-start justify-between gap-3 border-b border-black/[0.06] pb-3.5">
                            <div class="flex items-center gap-3 min-w-0">
                                <div class="w-9 h-9 rounded-[9px] ${{emblemBg}} flex items-center justify-center font-bold text-[12px] shrink-0">
                                    ${{emblemLabel}}
                                </div>
                                <div class="min-w-0">
                                    <h3 class="text-[14px] font-semibold text-[#0b0b0b] truncate">
                                        ${{escapeHtml(acc.name)}}
                                    </h3>
                                    <div class="flex flex-wrap items-center gap-1.5 mt-1">
                                        <span class="text-[11px] text-black/40 font-mono">${{acc.id}}</span>
                                        ${{platformBadge}}
                                        ${{sourcesBadge}}
                                    </div>
                                </div>
                            </div>
                            <button onclick="toggleAccount('${{acc.id}}')" class="h-7 px-3 rounded-full text-[12px] font-medium shrink-0 transition ${{acc.enabled ? 'bg-[#0b0b0b] text-white hover:bg-black/80' : 'bg-black/[0.06] text-black/50 hover:text-[#0b0b0b]'}}">
                                ${{acc.enabled ? '啟用中' : '已暫停'}}
                            </button>
                        </div>

                        <!-- 策略簡介區塊 -->
                        <div class="rd-widget p-3 space-y-1.5">
                            <div class="flex flex-wrap items-center justify-between gap-1.5">
                                <span class="text-[11px] font-medium text-black/50">營運使命與排程</span>
                                <div class="flex flex-wrap items-center gap-1.5">${{scheduleBadge}}</div>
                            </div>
                            <p class="text-[12px] text-black/80 line-clamp-2 leading-relaxed">
                                ${{escapeHtml(acc.strategy_prompt || '依設定自動採集、改寫與互動維護。')}}
                            </p>
                        </div>

                        <!-- 參數詳細資訊 -->
                        <div class="grid grid-cols-2 gap-3 text-[12px] px-1">
                            <div>
                                <span class="text-black/40 block text-[11px]">定位主題</span>
                                <span class="font-medium text-[#0b0b0b] truncate block mt-0.5">${{escapeHtml(topicLabel)}}</span>
                            </div>
                            <div>
                                <span class="text-black/40 block text-[11px]">指定來源與行為</span>
                                <span class="font-medium text-[#0b0b0b] truncate block mt-0.5">${{escapeHtml(sourceDetail)}}</span>
                            </div>
                            <div class="col-span-2 flex flex-wrap items-center justify-between gap-2 pt-2.5 border-t border-black/[0.06]">
                                <div class="flex flex-wrap items-center gap-1.5">
                                    ${{sessionBadge}}
                                    ${{stateBadge}}
                                </div>
                                <span class="text-[11px] font-mono text-black/40">${{acc.status?.timestamp || ''}}</span>
                            </div>
                        </div>

                        ${{isRunning ? `
                            <div class="bg-black/[0.03] border border-black/[0.08] px-3 py-2 rounded-lg flex items-center gap-2.5 text-[12px] text-[#0b0b0b]">
                                <div class="animate-spin rounded-full h-3.5 w-3.5 border-2 border-[#0b0b0b] border-t-transparent"></div>
                                <span class="font-medium truncate">${{acc.status.step}}: ${{acc.status.message}}</span>
                            </div>
                        ` : ''}}

                        ${{isFailed ? `
                            <div class="bg-rose-50/70 border border-rose-200 p-3 rounded-lg space-y-1.5 text-[12px]">
                                <div class="flex items-center justify-between">
                                    <span class="text-rose-700 font-semibold">${{escapeHtml(acc.error.failed_step || '執行異常')}}</span>
                                    <button onclick="copyText('${{escapeForJs(acc.error.traceback)}}', this)" class="text-[11px] text-rose-700 underline">複製日誌</button>
                                </div>
                                <pre class="text-rose-800/80 text-[11px] font-mono whitespace-pre-wrap max-h-20 overflow-y-auto">${{escapeHtml(acc.error.error_message)}}</pre>
                            </div>
                        ` : ''}}

                        <!-- 卡片底部動作按鈕 -->
                        <div class="flex flex-wrap items-center justify-between gap-2 pt-2.5 border-t border-black/[0.06]">
                            <div class="flex flex-wrap items-center gap-1.5">
                                <button onclick="triggerAccount('${{acc.id}}', this)" ${{isRunning ? 'disabled' : ''}} class="rd-pill-dark h-7 px-3 text-[12px] font-medium disabled:opacity-40">
                                    ⚡ 點火
                                </button>
                                <button onclick="copyAccountSession('${{acc.id}}', this)" class="rd-pill-soft h-7 px-3 text-[12px] font-medium">
                                    複製 Session
                                </button>
                                <button onclick="openPersonaModal('${{acc.id}}')" class="rd-pill-white h-7 px-3 text-[12px] font-medium">
                                    AI 人設與覆盤
                                </button>
                            </div>
                            <div class="flex items-center gap-2 text-[12px]">
                                <button onclick="openEditAccountModal('${{acc.id}}')" class="text-black/50 hover:text-[#0b0b0b] transition">編輯</button>
                                <button onclick="deleteAccount('${{acc.id}}', '${{escapeForJs(acc.name)}}')" class="text-rose-600/80 hover:text-rose-700 transition">刪除</button>
                            </div>
                        </div>
                    </div>
                `;
            }}

            // 工具函式
            function escapeHtml(str) {{
                if (!str) return '';
                return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
            }}
            function escapeForJs(str) {{
                if (!str) return '';
                return encodeURIComponent(str);
            }}

            function copyText(encodedStr, btn) {{
                const decoded = decodeURIComponent(encodedStr);
                navigator.clipboard.writeText(decoded).then(() => {{
                    const orig = btn.innerText;
                    btn.innerText = '✅ 已複製！';
                    setTimeout(() => {{ btn.innerText = orig; }}, 2000);
                }});
            }}

            async function copyAccountSession(accId, btn) {{
                try {{
                    const res = await fetch(`/api/accounts/${{accId}}/session`);
                    const data = await res.json();
                    if (data.session) {{
                        navigator.clipboard.writeText(data.session).then(() => {{
                            const orig = btn.innerText;
                            btn.innerText = '✅ Session 已複製！';
                            setTimeout(() => {{ btn.innerText = orig; }}, 2000);
                        }});
                    }} else {{
                        alert("此帳號尚未設定 Session Cookie！");
                    }}
                }} catch (e) {{
                    alert("獲取 Session 失敗: " + e);
                }}
            }}

            // Modal 操作
            function populateRegionsSelect(selectedVal) {{
                const sel = document.getElementById('acc-region');
                sel.innerHTML = AVAILABLE_REGIONS.map(r => `
                    <option value="${{r}}" ${{r === selectedVal ? 'selected' : ''}}>${{r}}</option>
                `).join('');
            }}

            function handleTargetPlatformChange(targetVal) {{
                const target = targetVal || document.getElementById('acc-target-platform').value;
                const labelSession = document.getElementById('label-session-cookie');
                const lblThreads = document.getElementById('lbl-source-threads');
                const chkThreads = document.getElementById('src-threads');

                if (target === 'Facebook') {{
                    labelSession.innerText = '🎯 該帳號專屬 Facebook【發布貼文】Cookie (JSON)*';
                    if (lblThreads) lblThreads.classList.remove('hidden');
                }} else {{
                    labelSession.innerText = '🎯 該帳號專屬 Threads【發布貼文】Cookie (JSON)*';
                    if (lblThreads) lblThreads.classList.add('hidden');
                    if (chkThreads) chkThreads.checked = false;
                }}
            }}

            function updateScheduleFields() {{
                const schedType = document.querySelector('input[name="schedule_type"]:checked')?.value || 'interval';
                const fixedBox = document.getElementById('sched-fixed-box');
                const intervalBox = document.getElementById('sched-interval-box');
                if (schedType === 'fixed_times') {{
                    fixedBox.classList.remove('hidden');
                    intervalBox.classList.add('hidden');
                }} else if (schedType === 'interval') {{
                    fixedBox.classList.add('hidden');
                    intervalBox.classList.remove('hidden');
                }} else {{
                    fixedBox.classList.add('hidden');
                    intervalBox.classList.add('hidden');
                }}
            }}

            function openAddAccountModal() {{
                document.getElementById('modal-account-title').innerText = '➕ 新增獨立 AI Agent 帳號工作台';
                document.getElementById('acc-id').value = '';
                document.getElementById('acc-name').value = '';
                document.getElementById('acc-game').value = '';
                document.getElementById('acc-subreddit').value = '';
                document.getElementById('acc-tags').value = '';
                document.getElementById('acc-strategy').value = '目標是最大化粉絲與關注度，優先挑選該領域最有料、最好笑之即時爆文。';
                document.getElementById('acc-upvotes').value = '100';
                document.getElementById('acc-session').value = '';
                document.getElementById('acc-enabled').checked = true;
                document.getElementById('acc-target-platform').value = 'Threads';
                document.getElementById('acc-discovery-mode').value = 'rising';

                document.getElementById('src-baha').checked = true;
                document.getElementById('src-reddit').checked = true;
                document.getElementById('src-x').checked = true;
                document.getElementById('src-twitch').checked = true;
                document.getElementById('src-threads').checked = false;

                document.getElementById('sched-interval').checked = true;
                document.getElementById('acc-interval-minutes').value = '180';
                document.getElementById('acc-fixed-times').value = '12:30, 18:30, 22:00';
                updateScheduleFields();

                document.getElementById('acc-enable-fast-track').checked = true;
                document.getElementById('acc-fast-track-min-upvotes').value = '300';
                document.getElementById('acc-cooldown-minutes').value = '45';

                handleTargetPlatformChange('Threads');
                populateRegionsSelect("台灣 (繁體中文)");
                document.getElementById('modal-account').classList.remove('hidden');
            }}

            function openEditAccountModal(accId) {{
                const acc = (currentData?.accounts || []).find(a => a.id === accId);
                if (!acc) return;

                document.getElementById('modal-account-title').innerText = '⚙️ 編輯獨立 AI Agent 帳號工作台';
                document.getElementById('acc-id').value = acc.id;
                document.getElementById('acc-name').value = acc.name || '';
                document.getElementById('acc-game').value = acc.game_name || '';
                document.getElementById('acc-subreddit').value = acc.subreddit || '';
                document.getElementById('acc-tags').value = acc.custom_tags || '';
                document.getElementById('acc-strategy').value = acc.strategy_prompt || '';
                document.getElementById('acc-upvotes').value = acc.min_upvotes || '100';
                document.getElementById('acc-enabled').checked = acc.enabled !== false;
                
                const targetPlat = acc.target_platform || 'Threads';
                document.getElementById('acc-target-platform').value = targetPlat;
                document.getElementById('acc-discovery-mode').value = acc.discovery_mode || 'rising';
                
                const sources = acc.source_platforms || [acc.source_platform || 'Reddit'];
                document.getElementById('src-baha').checked = sources.includes('巴哈姆特');
                document.getElementById('src-reddit').checked = sources.includes('Reddit');
                document.getElementById('src-x').checked = sources.includes('X');
                document.getElementById('src-twitch').checked = sources.includes('Twitch');
                document.getElementById('src-threads').checked = sources.includes('Threads');

                const schedType = acc.schedule_type || 'interval';
                if (schedType === 'fixed_times') document.getElementById('sched-fixed').checked = true;
                else if (schedType === 'manual') document.getElementById('sched-manual').checked = true;
                else document.getElementById('sched-interval').checked = true;

                document.getElementById('acc-fixed-times').value = acc.fixed_times || '12:30, 18:30, 22:00';
                document.getElementById('acc-interval-minutes').value = acc.interval_minutes || 180;
                updateScheduleFields();

                document.getElementById('acc-enable-fast-track').checked = acc.enable_fast_track !== false;
                document.getElementById('acc-fast-track-min-upvotes').value = acc.fast_track_min_upvotes || 300;
                document.getElementById('acc-cooldown-minutes').value = acc.cooldown_minutes || 45;

                handleTargetPlatformChange(targetPlat);
                populateRegionsSelect(acc.target_region || "台灣 (繁體中文)");

                fetch(`/api/accounts/${{accId}}/session`).then(r => r.json()).then(d => {{
                    document.getElementById('acc-session').value = d.session || '';
                }});

                document.getElementById('modal-account').classList.remove('hidden');
            }}

            function closeAccountModal() {{
                document.getElementById('modal-account').classList.add('hidden');
            }}

            async function handleAccountFormSubmit(e) {{
                e.preventDefault();
                const form = document.getElementById('form-account');
                const formData = new FormData(form);

                const selectedSources = [];
                form.querySelectorAll('input[name="source_platforms"]:checked').forEach(cb => {{
                    selectedSources.push(cb.value);
                }});
                if (selectedSources.length === 0) {{
                    alert("請至少勾選一個來源監控雷達平台！");
                    return;
                }}

                const schedType = form.querySelector('input[name="schedule_type"]:checked')?.value || 'interval';

                const payload = {{
                    id: formData.get('id') || undefined,
                    name: formData.get('name'),
                    target_platform: formData.get('target_platform') || 'Threads',
                    source_platforms: selectedSources,
                    source_platform: selectedSources[0],
                    strategy_prompt: formData.get('strategy_prompt') || '',
                    schedule_type: schedType,
                    fixed_times: formData.get('fixed_times') || '12:30, 18:30, 22:00',
                    interval_minutes: parseInt(formData.get('interval_minutes') || '180', 10),
                    discovery_mode: formData.get('discovery_mode') || 'rising',
                    target_region: formData.get('target_region'),
                    game_name: formData.get('game_name'),
                    subreddit: formData.get('subreddit'),
                    custom_tags: formData.get('custom_tags') || '',
                    min_upvotes: parseInt(formData.get('min_upvotes') || '100', 10),
                    enable_fast_track: formData.get('enable_fast_track') === 'on',
                    fast_track_min_upvotes: parseInt(formData.get('fast_track_min_upvotes') || '300', 10),
                    cooldown_minutes: parseInt(formData.get('cooldown_minutes') || '45', 10),
                    enabled: formData.get('enabled') === 'on',
                    session_data: formData.get('session_data') || undefined
                }};

                try {{
                    const res = await fetch('/api/accounts/save', {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify(payload)
                    }});
                    const result = await res.json();
                    if (result.status === 'success') {{
                        closeAccountModal();
                        fetchDashboardData();
                    }}
                }} catch (err) {{
                    alert("儲存帳號失敗: " + err);
                }}
            }}

            async function toggleAccount(accId) {{
                await fetch(`/api/accounts/${{accId}}/toggle`, {{ method: 'POST' }});
                fetchDashboardData();
            }}

            async function deleteAccount(accId, rawName) {{
                const name = decodeURIComponent(rawName);
                if (confirm("確定要刪除帳號工作台【" + name + "】嗎？\\n此操作將刪除此帳號的專屬設定與 Session。")) {{
                    await fetch(`/api/accounts/${{accId}}/delete`, {{ method: 'POST' }});
                    fetchDashboardData();
                }}
            }}

            async function triggerAccount(accId, btn) {{
                if (btn) {{
                    btn.disabled = true;
                    btn.innerText = '⏳ 啟動中...';
                }}
                await fetch(`/api/accounts/${{accId}}/trigger`, {{ method: 'POST' }});
                setTimeout(fetchDashboardData, 1000);
            }}

            async function triggerAllAccounts() {{
                const btn = document.getElementById('btn-trigger-all');
                if (btn) {{
                    btn.disabled = true;
                    btn.innerText = '⏳ 排隊點火中...';
                }}
                if (confirm("確定要一鍵點火所有已啟用的帳號工作台嗎？\\n系統將排隊依序執行每個帳號的搬運與發布任務。")) {{
                    await fetch('/api/trigger-all', {{ method: 'POST' }});
                    setTimeout(fetchDashboardData, 1000);
                }} else if (btn) {{
                    btn.disabled = false;
                    btn.innerHTML = '<span>⚡ 一鍵點火所有啟用帳號</span>';
                }}
            }}

            // 全域設定 Modal
            function openGlobalSettingsModal() {{
                const g = currentData?.global_settings || {{}};
                document.getElementById('global-base-url').value = g.AI_BASE_URL || '';
                document.getElementById('global-api-key').value = g.AI_API_KEY || '';
                document.getElementById('global-model').value = g.AI_MODEL || 'gemini-2.5-flash';
                document.getElementById('modal-global-settings').classList.remove('hidden');
            }}

            function closeGlobalSettingsModal() {{
                document.getElementById('modal-global-settings').classList.add('hidden');
            }}

            async function handleGlobalSettingsSubmit(e) {{
                e.preventDefault();
                const payload = {{
                    AI_BASE_URL: document.getElementById('global-base-url').value.trim(),
                    AI_API_KEY: document.getElementById('global-api-key').value.trim(),
                    AI_MODEL: document.getElementById('global-model').value.trim()
                }};

                try {{
                    await fetch('/api/global-settings', {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify(payload)
                    }});
                    closeGlobalSettingsModal();
                    fetchDashboardData();
                    alert("全域 AI 設定已成功更新！");
                }} catch (err) {{
                    alert("儲存 AI 設定失敗: " + err);
                }}
            }}

            // 來源爬蟲 Cookie 管理 (X / FB 爬文)
            async function pasteToElement(elemId) {{
                try {{
                    const text = await navigator.clipboard.readText();
                    if (text) {{
                        document.getElementById(elemId).value = text;
                    }} else {{
                        alert("剪貼簿目前為空！");
                    }}
                }} catch (e) {{
                    alert("請手動在文字框內按 Ctrl+V 貼上 Cookie。");
                }}
            }}

            async function openGlobalCookiesModal() {{
                try {{
                    const res = await fetch('/api/global-cookies');
                    const d = await res.json();
                    
                    const xBadge = document.getElementById('badge-x-cookie-status');
                    const xArea = document.getElementById('global-x-cookie');
                    if (d.x && d.x.has_session) {{
                        xBadge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-emerald-950 text-emerald-400 border border-emerald-700 font-semibold';
                        xBadge.innerText = `✅ 已配置 (${{d.x.cookies_count}} 筆 Cookie)`;
                        xArea.value = d.x.content || '';
                    }} else {{
                        xBadge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-amber-950 text-amber-400 border border-amber-700 font-semibold';
                        xBadge.innerText = '⚠️ 尚未設定';
                        xArea.value = '';
                    }}

                    const fbBadge = document.getElementById('badge-fb-cookie-status');
                    const fbArea = document.getElementById('global-fb-scraper-cookie');
                    if (d.facebook_scraper && d.facebook_scraper.has_session) {{
                        fbBadge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-emerald-950 text-emerald-400 border border-emerald-700 font-semibold';
                        fbBadge.innerText = `✅ 已配置 (${{d.facebook_scraper.cookies_count}} 筆 Cookie)`;
                        fbArea.value = d.facebook_scraper.content || '';
                    }} else {{
                        fbBadge.className = 'text-[10px] px-2 py-0.5 rounded-full bg-amber-950 text-amber-400 border border-amber-700 font-semibold';
                        fbBadge.innerText = '⚠️ 尚未設定';
                        fbArea.value = '';
                    }}

                    document.getElementById('modal-global-cookies').classList.remove('hidden');
                }} catch (e) {{
                    alert("載入爬蟲 Cookie 設定失敗: " + e);
                }}
            }}

            function closeGlobalCookiesModal() {{
                document.getElementById('modal-global-cookies').classList.add('hidden');
            }}

            async function saveGlobalCookie(platform) {{
                const elemId = platform === 'x' ? 'global-x-cookie' : 'global-fb-scraper-cookie';
                const val = document.getElementById(elemId).value.trim();
                if (!val) {{
                    if (!confirm("確定要清空此平台的爬蟲 Cookie 嗎？")) return;
                }}
                try {{
                    const res = await fetch('/api/global-cookies/save', {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ platform: platform, cookie_data: val }})
                    }});
                    const d = await res.json();
                    if (d.status === 'success') {{
                        alert(d.message || "已儲存！");
                        openGlobalCookiesModal();
                    }} else {{
                        alert("儲存失敗: " + (d.message || "未知錯誤"));
                    }}
                }} catch (e) {{
                    alert("儲存請求失敗: " + e);
                }}
            }}

            // 矩陣營運情報簡報 Modal
            async function openAnalyticsModal() {{
                try {{
                    const res = await fetch('/api/analytics');
                    const d = await res.json();

                    document.getElementById('analytics-total-posts').innerText = d.total_posts || 0;
                    document.getElementById('analytics-fast-track-count').innerText = d.fast_track_count || 0;

                    // 來源分佈標籤
                    const srcBreakdown = document.getElementById('analytics-sources-breakdown');
                    const platforms = Object.entries(d.platform_breakdown || {{}});
                    if (platforms.length === 0) {{
                        srcBreakdown.innerHTML = '<span class="text-gray-500">無數據</span>';
                    }} else {{
                        srcBreakdown.innerHTML = platforms.map(([k, v]) => `
                            <span class="px-1.5 py-0.5 rounded bg-gray-800 text-sky-300 font-mono">${{escapeHtml(k)}}: ${{v}}</span>
                        `).join('');
                    }}

                    // 峰值時段
                    const hours = Object.entries(d.hour_breakdown || {{}});
                    if (hours.length > 0) {{
                        hours.sort((a, b) => b[1] - a[1]);
                        document.getElementById('analytics-peak-hour').innerText = `${{hours[0][0]}}:00 (共 ${{hours[0][1]}} 篇)`;
                    }} else {{
                        document.getElementById('analytics-peak-hour').innerText = '暫無';
                    }}

                    // 最近紀錄表格
                    const tbody = document.getElementById('analytics-table-body');
                    const logs = d.recent_logs || [];
                    if (logs.length === 0) {{
                        tbody.innerHTML = `<tr><td colspan="6" class="p-6 text-center text-gray-500">尚無營運數據記錄。系統定時巡航或手動點火成功後將自動記入！</td></tr>`;
                    }} else {{
                        tbody.innerHTML = logs.map(item => `
                            <tr class="hover:bg-gray-950/50">
                                <td class="p-2.5 font-mono text-gray-400 whitespace-nowrap">${{item.logged_at || ''}}</td>
                                <td class="p-2.5 font-medium text-white">${{escapeHtml(item.acc_name || item.acc_id)}}</td>
                                <td class="p-2.5"><span class="px-1.5 py-0.5 rounded bg-gray-800 text-sky-300 font-mono">${{escapeHtml(item.source_platform || '')}}</span></td>
                                <td class="p-2.5 max-w-[200px]">
                                    <div class="truncate font-medium text-gray-200" title="${{escapeHtml(item.title || '')}}">${{escapeHtml(item.title || item.post_id || '')}}</div>
                                    <div class="text-[10px] text-amber-400 font-mono">👍 ${{item.upvotes || 0}} 讚</div>
                                </td>
                                <td class="p-2.5 whitespace-nowrap">
                                    ${{item.is_fast_track 
                                        ? '<span class="px-2 py-0.5 rounded-full bg-amber-950 text-amber-300 border border-amber-800 font-bold text-[10px]">🚨 自主插隊</span>' 
                                        : '<span class="px-2 py-0.5 rounded-full bg-gray-800 text-gray-300 text-[10px]">🕒 常規定時</span>'}}
                                </td>
                                <td class="p-2.5 text-gray-400 max-w-[240px] text-[11px] leading-relaxed">
                                    ${{escapeHtml(item.curation_reason || 'AI 綜合評選為最有料爆款')}}
                                </td>
                            </tr>
                        `).join('');
                    }}

                    document.getElementById('modal-analytics').classList.remove('hidden');
                }} catch (e) {{
                    alert("載入營運情報失敗: " + e);
                }}
            }}

            function closeAnalyticsModal() {{
                document.getElementById('modal-analytics').classList.add('hidden');
            }}

            // =================== 戰役重大事件日曆 Modal ===================
            let currentMilestonesAccId = null;

            async function openMilestonesModal(accId) {{
                currentMilestonesAccId = accId;
                const acc = (currentData?.accounts || []).find(a => a.id === accId);
                const accName = acc ? acc.name : accId;
                document.getElementById('milestones-modal-acc-title').innerText = `📅 【${{escapeHtml(accName)}}】戰役行事曆與重大事件`;
                document.getElementById('mile-acc-id').value = accId;

                try {{
                    const res = await fetch(`/api/accounts/${{accId}}/milestones`);
                    const d = await res.json();
                    renderMilestonesModalContent(d);
                    document.getElementById('modal-milestones').classList.remove('hidden');
                }} catch (e) {{
                    alert("載入戰役事件日曆失敗: " + e);
                }}
            }}

            function closeMilestonesModal() {{
                document.getElementById('modal-milestones').classList.add('hidden');
            }}

            function renderMilestonesModalContent(data) {{
                const camp = data.campaign_status || {{ phase: 'CRUISE', badge_text: '⚡ 常規巡航' }};
                const bannerEl = document.getElementById('milestones-active-banner');

                let bannerStyle = 'bg-indigo-950/40 border-indigo-800 text-indigo-300';
                let phaseDesc = '無緊急大作事件，維持常態爆文巡航掃描。';
                if (camp.phase === 'WARMUP') {{
                    bannerStyle = 'bg-amber-950/70 border-amber-500 text-amber-200 animate-pulse';
                    phaseDesc = '🔥 預熱衝刺期生效中！AI 自動加權優先挑選該大作之預告、規格、試玩與倒數爆文。';
                }} else if (camp.phase === 'LAUNCH_DAY') {{
                    bannerStyle = 'bg-red-950/80 border-red-500 text-red-200 font-bold';
                    phaseDesc = '🚨 正式引爆日！全網流量年度高峰，AI 優先鎖定首發實機體驗與初見神操作！';
                }} else if (camp.phase === 'AFTERMATH') {{
                    bannerStyle = 'bg-emerald-950/60 border-emerald-500 text-emerald-200';
                    phaseDesc = '📈 餘波收割期！AI 轉向鎖定逃課配裝、新手避坑、深度彩蛋與翻車笑點。';
                }}

                bannerEl.className = `p-3.5 rounded-xl border flex flex-col sm:flex-row sm:items-center justify-between text-xs gap-2 ${{bannerStyle}}`;
                bannerEl.innerHTML = `
                    <div>
                        <div class="font-bold text-sm">${{escapeHtml(camp.badge_text)}}</div>
                        <div class="text-[11px] opacity-90 mt-0.5">${{phaseDesc}}</div>
                    </div>
                    <span class="text-[10px] px-2 py-0.5 rounded bg-black/40 border border-white/20 whitespace-nowrap">階段：${{camp.phase}}</span>
                `;

                // 渲染現有事件
                const listEl = document.getElementById('milestones-list-container');
                const milestones = data.milestones || [];
                if (milestones.length === 0) {{
                    listEl.innerHTML = `<div class="text-xs text-gray-500 p-4 bg-gray-950/50 rounded-xl border border-gray-800 text-center">目前尚未排定任何未來重大事件。請在下方新增如《GTA 6》上市或新 DLC 測試！</div>`;
                }} else {{
                    listEl.innerHTML = milestones.map(m => `
                        <div class="bg-gray-950 border border-gray-800 p-3 rounded-xl flex items-center justify-between gap-3 text-xs">
                            <div class="space-y-1">
                                <div class="font-bold text-white flex items-center gap-2">
                                    <span>${{escapeHtml(m.title)}}</span>
                                    <span class="text-[10px] px-2 py-0.5 rounded bg-amber-950 text-amber-400 border border-amber-800 font-mono">📅 ${{m.target_date}}</span>
                                </div>
                                ${{m.notes ? `<p class="text-[11px] text-gray-400">${{escapeHtml(m.notes)}}</p>` : ''}}
                                ${{m.keywords && m.keywords.length > 0 ? `
                                    <div class="flex flex-wrap gap-1 pt-0.5">
                                        ${{m.keywords.map(k => `<span class="text-[9px] px-1.5 py-0.5 rounded bg-gray-900 text-gray-400">#${{escapeHtml(k)}}</span>`).join('')}}
                                    </div>
                                ` : ''}}
                            </div>
                            <button onclick="deleteMilestone('${{m.id}}')" class="text-gray-500 hover:text-red-400 px-2 py-1 text-xs transition">
                                🗑️ 刪除
                            </button>
                        </div>
                    `).join('');
                }}

                // 渲染 AI 探測候選
                const discEl = document.getElementById('milestones-discovered-container');
                const discovered = data.discovered || [];
                if (discovered.length === 0) {{
                    discEl.innerHTML = `<div class="text-xs text-gray-500 p-3 bg-gray-950/60 rounded-xl border border-gray-800 text-center">目前無待採納線索。AI 每次掃描貼文若探測到發售日或測試情報將自動在此推薦！</div>`;
                }} else {{
                    discEl.innerHTML = discovered.map(d => `
                        <div class="bg-purple-950/30 border border-purple-900/50 p-3 rounded-xl flex items-center justify-between gap-3 text-xs">
                            <div class="space-y-0.5">
                                <div class="font-bold text-purple-200 flex items-center gap-2">
                                    <span>💡 ${{escapeHtml(d.title)}}</span>
                                    <span class="text-[10px] text-purple-400 font-mono">預計：${{d.target_date}}</span>
                                </div>
                                <div class="text-[10px] text-gray-400 truncate max-w-md">來源線索：${{escapeHtml(d.source_title || '')}}</div>
                            </div>
                            <button onclick="approveDiscoveredMilestone('${{d.id}}')" class="bg-purple-600 hover:bg-purple-500 text-white font-bold px-3 py-1.5 rounded-lg text-xs whitespace-nowrap shadow-sm transition">
                                ✅ 採納加入戰役
                            </button>
                        </div>
                    `).join('');
                }}
            }}

            async function handleNewMilestoneSubmit(e) {{
                e.preventDefault();
                const accId = document.getElementById('mile-acc-id').value;
                const kwStr = document.getElementById('mile-keywords').value;
                const kwList = kwStr.split(/[,，]/).map(k => k.trim()).filter(k => k);

                const payload = {{
                    title: document.getElementById('mile-title').value.trim(),
                    target_date: document.getElementById('mile-target-date').value,
                    keywords: kwList,
                    notes: document.getElementById('mile-notes').value.trim(),
                    auto_discovered: false
                }};

                try {{
                    const res = await fetch(`/api/accounts/${{accId}}/milestones/save`, {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify(payload)
                    }});
                    const d = await res.json();
                    if (d.status === 'success') {{
                        document.getElementById('mile-title').value = '';
                        document.getElementById('mile-keywords').value = '';
                        document.getElementById('mile-notes').value = '';
                        openMilestonesModal(accId);
                        fetchDashboardData();
                    }}
                }} catch (err) {{
                    alert("新增事件失敗: " + err);
                }}
            }}

            async function deleteMilestone(mId) {{
                if (!confirm("確定要刪除此重大事件嗎？")) return;
                const accId = currentMilestonesAccId;
                try {{
                    await fetch(`/api/accounts/${{accId}}/milestones/delete`, {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ id: mId }})
                    }});
                    openMilestonesModal(accId);
                    fetchDashboardData();
                }} catch (err) {{
                    alert("刪除事件失敗: " + err);
                }}
            }}

            async function approveDiscoveredMilestone(discId) {{
                const accId = currentMilestonesAccId;
                try {{
                    await fetch(`/api/accounts/${{accId}}/milestones/approve-discovered`, {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ id: discId }})
                    }});
                    openMilestonesModal(accId);
                    fetchDashboardData();
                }} catch (err) {{
                    alert("採納事件失敗: " + err);
                }}
            }}

            // =================== Threads Bio 與每週成效覆盤 Modal ===================
            let currentPersonaAccId = null;

            async function openPersonaModal(accId) {{
                currentPersonaAccId = accId;
                const acc = (currentData?.accounts || []).find(a => a.id === accId);
                const accName = acc ? acc.name : accId;
                document.getElementById('persona-modal-title').innerHTML = `<span>Threads Bio 與每週成效覆盤 - 【${{escapeHtml(accName)}}】</span>`;
                switchPersonaTab('bio');

                try {{
                    const res = await fetch(`/api/accounts/${{accId}}/persona`);
                    const d = await res.json();
                    
                    document.getElementById('persona-live-bio').value = d.current_bio || '';
                    document.getElementById('chk-bio-auto-update').checked = d.bio_auto_update !== false;
                    document.getElementById('input-bio-update-time').value = d.bio_update_time || '09:00';

                    renderReflectionLogs(d.reflections || []);
                    document.getElementById('modal-persona-reflection').classList.remove('hidden');
                }} catch (e) {{
                    alert("載入資料失敗: " + e);
                }}
            }}

            function closePersonaModal() {{
                document.getElementById('modal-persona-reflection').classList.add('hidden');
            }}

            function switchPersonaTab(tab) {{
                const btnBio = document.getElementById('tab-btn-bio');
                const btnRef = document.getElementById('tab-btn-reflection');
                const contentBio = document.getElementById('tab-content-bio');
                const contentRef = document.getElementById('tab-content-reflection');

                if (tab === 'bio') {{
                    btnBio.className = "pb-2.5 text-purple-400 border-b-2 border-purple-500 transition font-bold";
                    btnRef.className = "pb-2.5 text-gray-400 hover:text-gray-200 transition font-bold";
                    contentBio.classList.remove('hidden');
                    contentRef.classList.add('hidden');
                }} else {{
                    btnBio.className = "pb-2.5 text-gray-400 hover:text-gray-200 transition font-bold";
                    btnRef.className = "pb-2.5 text-purple-400 border-b-2 border-purple-500 transition font-bold";
                    contentBio.classList.add('hidden');
                    contentRef.classList.remove('hidden');
                }}
            }}

            async function saveBioScheduleSettings() {{
                const accId = currentPersonaAccId;
                const payload = {{
                    current_bio: document.getElementById('persona-live-bio').value.trim(),
                    bio_auto_update: document.getElementById('chk-bio-auto-update').checked,
                    bio_update_time: document.getElementById('input-bio-update-time').value.trim()
                }};

                try {{
                    const res = await fetch(`/api/accounts/${{accId}}/persona/save`, {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify(payload)
                    }});
                    const d = await res.json();
                    if (d.status === 'success') {{
                        alert("✅ 每日 Bio 自動更新排程已儲存！");
                        fetchDashboardData();
                    }}
                }} catch (err) {{
                    alert("儲存排程失敗: " + err);
                }}
            }}

            async function generatePersonaBio() {{
                const accId = currentPersonaAccId;
                const bioArea = document.getElementById('persona-live-bio');
                const origVal = bioArea.value;
                bioArea.value = "⏳ AI 正在依據當前戰役倒數推演生活感 Bio，請稍候...";
                
                try {{
                    const res = await fetch(`/api/accounts/${{accId}}/generate-bio`, {{ method: 'POST' }});
                    const d = await res.json();
                    if (d.status === 'success' && d.bio) {{
                        bioArea.value = d.bio;
                    }} else {{
                        bioArea.value = origVal;
                        alert("生成 Bio 失敗: " + (d.message || "未知原因"));
                    }}
                }} catch (e) {{
                    bioArea.value = origVal;
                    alert("調用 AI 生成 Bio 失敗: " + e);
                }}
            }}

            async function syncBioToThreads() {{
                const accId = currentPersonaAccId;
                const bioText = document.getElementById('persona-live-bio').value.trim();
                if (!bioText) {{
                    alert("請先輸入 Bio 內容！");
                    return;
                }}

                const btn = document.getElementById('btn-sync-bio');
                const origHtml = btn.innerHTML;
                btn.disabled = true;
                btn.innerHTML = `<span>⏳ 正在同步至 Threads...</span>`;

                try {{
                    // 先存入帳號設定
                    await fetch(`/api/accounts/${{accId}}/persona/save`, {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ current_bio: bioText }})
                    }});

                    const res = await fetch(`/api/accounts/${{accId}}/sync-bio`, {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ bio: bioText }})
                    }});
                    const d = await res.json();
                    if (d.status === 'success') {{
                        alert("🎉 " + d.message);
                        fetchDashboardData();
                    }} else {{
                        alert("⚠️ 同步失敗: " + (d.message || "未知原因"));
                    }}
                }} catch (e) {{
                    alert("同步請求失敗: " + e);
                }} finally {{
                    btn.disabled = false;
                    btn.innerHTML = origHtml;
                }}
            }}

            async function runWeeklyReflection() {{
                const accId = currentPersonaAccId;
                const btn = document.getElementById('btn-run-reflection');
                const origHtml = btn.innerHTML;
                btn.disabled = true;
                btn.innerHTML = `<span>🧠 AI 分析覆盤中...</span>`;

                try {{
                    const res = await fetch(`/api/accounts/${{accId}}/run-reflection`, {{ method: 'POST' }});
                    const d = await res.json();
                    if (d.status === 'success') {{
                        const rRes = await fetch(`/api/accounts/${{accId}}/persona`);
                        const rData = await rRes.json();
                        renderReflectionLogs(rData.reflections || []);
                        alert("✅ 每週成效覆盤完成！已更新下週選材方針。");
                        fetchDashboardData();
                    }} else {{
                        alert("覆盤失敗: " + (d.message || "未知原因"));
                    }}
                }} catch (e) {{
                    alert("執行覆盤請求出錯: " + e);
                }} finally {{
                    btn.disabled = false;
                    btn.innerHTML = origHtml;
                }}
            }}

            function renderReflectionLogs(reflections) {{
                const container = document.getElementById('reflection-logs-container');
                if (!reflections || reflections.length === 0) {{
                    container.innerHTML = `<div class="text-xs text-gray-500 p-4 bg-gray-950/60 rounded-xl border border-gray-800 text-center">尚無覆盤歷史記錄。點擊上方『立即執行 AI 週覆盤』開始分析成效！</div>`;
                    return;
                }}

                const sorted = [...reflections].reverse();
                container.innerHTML = sorted.map((ref, idx) => `
                    <div class="bg-gray-950/90 border border-gray-800 p-3.5 rounded-xl space-y-2">
                        <div class="flex items-center justify-between text-[11px] border-b border-gray-800/80 pb-1.5 font-bold text-purple-300">
                            <span>📅 營運覆盤記錄 (${{ref.created_at || '剛剛'}})</span>
                        </div>
                        
                        <div class="text-gray-200 text-xs leading-relaxed">
                            <span class="text-emerald-400 font-bold">💡 成效觀察：</span>
                            <span>${{escapeHtml(ref.insight_summary || ref.reflection_summary || '')}}</span>
                        </div>

                        ${{ref.tuned_strategy ? `
                            <div class="pt-1 border-t border-gray-800/60 text-xs text-gray-300 leading-relaxed">
                                <span class="text-indigo-400 font-bold">🎯 下週選材方針：</span>
                                <span>${{escapeHtml(ref.tuned_strategy)}}</span>
                            </div>
                        ` : ''}}
                    </div>
                `).join('');
            }}

            // =================== 每日例外審查工作台 (燈塔二 Option A) ===================
            async function openExceptionsModal() {{
                try {{
                    const res = await fetch('/api/exceptions');
                    const exs = await res.json();
                    renderExceptionsList(exs);
                    document.getElementById('modal-exceptions').classList.remove('hidden');
                }} catch (e) {{
                    alert("載入例外清單失敗: " + e);
                }}
            }}

            function closeExceptionsModal() {{
                document.getElementById('modal-exceptions').classList.add('hidden');
            }}

            function zoomImage(url) {{
                if (!url) return;
                document.getElementById('zoom-img-element').src = url;
                document.getElementById('modal-image-zoom').classList.remove('hidden');
            }}

            function closeImageZoom() {{
                document.getElementById('modal-image-zoom').classList.add('hidden');
            }}

            async function resolveException(exId, action) {{
                try {{
                    const res = await fetch(`/api/exceptions/${{exId}}/resolve`, {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ action: action }})
                    }});
                    const d = await res.json();
                    if (d.status === 'success') {{
                        openExceptionsModal();
                        fetchDashboardData();
                    }} else {{
                        alert("更新失敗: " + d.message);
                    }}
                }} catch (e) {{
                    alert("請求失敗: " + e);
                }}
            }}

            function copyExceptionSummary(title, platform, permalink, ruleId, reason, score, content) {{
                const text = `【例外審查與規則提煉討論】\n- 來源平台：${{platform}} (熱度: ${{score}} 讚)\n- 原文標題：${{title}}\n- 原文網址：${{permalink}}\n- 命中例外規則：${{ruleId}} (${{reason}})\n- 內容摘要：${{content}}\n\n我的具體篩選想法與方針：`;
                navigator.clipboard.writeText(text).then(() => {{
                    alert("📋 已複製例外貼文摘要至剪貼簿！可直接貼在對話中與我對接討論新規則。");
                }}).catch(() => {{
                    alert("複製失敗，請手動複製。");
                }});
            }}

            function renderExceptionsList(exs) {{
                const container = document.getElementById('exceptions-list-container');
                const badge = document.getElementById('badge-exception-count');
                const pending = (exs || []).filter(e => e.status === 'PENDING_REVIEW');
                if (badge) badge.innerText = pending.length;

                if (!exs || exs.length === 0) {{
                    container.innerHTML = `<div class="text-center py-12 text-gray-500 text-xs">目前暫無任何例外標註貼文。所有候選文均正常通過或被既有規則明確淘汰。</div>`;
                    return;
                }}

                container.innerHTML = exs.map(e => `
                    <div class="bg-gray-950/90 border ${{e.status === 'PENDING_REVIEW' ? 'border-rose-800/80 shadow-md shadow-rose-950/20' : 'border-gray-800'}} p-4 rounded-xl space-y-3 text-xs">
                        <div class="flex items-center justify-between border-b border-gray-800 pb-2">
                            <div class="flex items-center gap-2">
                                <span class="px-2 py-0.5 rounded text-[10px] font-bold ${{e.status === 'PENDING_REVIEW' ? 'bg-rose-950 text-rose-300 border border-rose-800' : (e.status === 'APPROVED' ? 'bg-emerald-950 text-emerald-300 border border-emerald-800' : 'bg-gray-800 text-gray-400')}}">
                                    ${{e.status === 'PENDING_REVIEW' ? '⏳ 待人工審查' : (e.status === 'APPROVED' ? '✅ 已批准' : '❌ 已淘汰')}}
                                </span>
                                <span class="text-indigo-400 font-bold">${{escapeHtml(e.source_platform || '未知')}}</span>
                                <span class="text-gray-400">👍 ${{e.score || 0}}</span>
                                <span class="text-gray-500 font-mono text-[10px]">${{e.exception_id || ''}}</span>
                            </div>
                            <span class="text-gray-500 text-[10px]">${{e.created_at || ''}}</span>
                        </div>

                        <div class="grid grid-cols-1 md:grid-cols-4 gap-3">
                            ${{e.media_url ? `
                                <div class="md:col-span-1">
                                    <img src="${{e.media_url}}" onclick="zoomImage('${{e.media_url}}')" class="w-full h-28 object-cover rounded-lg border border-gray-800 cursor-zoom-in hover:opacity-90 transition" title="點擊放大圖片">
                                    <span class="text-[10px] text-gray-500 block text-center mt-1">🔍 點擊圖片放大</span>
                                </div>
                            ` : ''}}
                            <div class="${{e.media_url ? 'md:col-span-3' : 'col-span-4'}} space-y-2">
                                <h4 class="font-bold text-white text-sm">
                                    ${{e.permalink ? `<a href="${{e.permalink}}" target="_blank" class="hover:underline text-blue-400">${{escapeHtml(e.title || '')}}</a>` : escapeHtml(e.title || '')}}
                                </h4>
                                <div class="bg-rose-950/40 border border-rose-800/60 p-2.5 rounded-lg text-rose-200 text-xs">
                                    <span class="font-bold text-rose-400">⚠️ 例外標註原因 (${{e.rule_id || 'EX'}}): </span>
                                    <span>${{escapeHtml(e.reason || '')}}</span>
                                </div>
                                <p class="text-gray-400 text-xs line-clamp-3 bg-gray-900/60 p-2 rounded border border-gray-800 font-sans">
                                    ${{escapeHtml(e.full_content || '')}}
                                </p>
                            </div>
                        </div>

                        ${{e.status === 'PENDING_REVIEW' ? `
                            <div class="flex items-center justify-end gap-2 pt-2 border-t border-gray-800/60">
                                <button onclick="copyExceptionSummary('${{escapeForJs(e.title || '')}}', '${{escapeForJs(e.source_platform || '')}}', '${{escapeForJs(e.permalink || '')}}', '${{escapeForJs(e.rule_id || '')}}', '${{escapeForJs(e.reason || '')}}', '${{e.score || 0}}', '${{escapeForJs(e.full_content || '')}}')" class="bg-gray-800 hover:bg-gray-700 text-purple-300 border border-purple-800/50 px-3 py-1.5 rounded-lg text-xs font-semibold transition flex items-center gap-1">
                                    <span>💬 複製對接摘要 (與 AI 討論建立新規則)</span>
                                </button>
                                <button onclick="resolveException('${{e.exception_id}}', 'REJECTED')" class="bg-gray-800 hover:bg-red-950 text-gray-300 hover:text-red-300 border border-gray-700 px-3 py-1.5 rounded-lg text-xs transition">
                                    <span>❌ 淘汰</span>
                                </button>
                                <button onclick="resolveException('${{e.exception_id}}', 'APPROVED')" class="bg-emerald-600 hover:bg-emerald-500 text-white font-bold px-3.5 py-1.5 rounded-lg text-xs transition shadow-sm">
                                    <span>✅ 批准發布</span>
                                </button>
                            </div>
                        ` : ''}}
                    </div>
                `).join('');
            }}

            // =================== 內容篩選規則庫 (燈塔二) ===================
            async function openRulesModal() {{
                try {{
                    const res = await fetch('/api/rules');
                    const d = await res.json();
                    renderRulesList(d.rules || []);
                    document.getElementById('modal-rules').classList.remove('hidden');
                }} catch (e) {{
                    alert("載入規則庫失敗: " + e);
                }}
            }}

            function closeRulesModal() {{
                document.getElementById('modal-rules').classList.add('hidden');
            }}

            function renderRulesList(rules) {{
                const container = document.getElementById('rules-list-container');
                if (!rules || rules.length === 0) {{
                    container.innerHTML = `<div class="text-center py-8 text-gray-500 text-xs">目前暫無規則。</div>`;
                    return;
                }}

                container.innerHTML = rules.map(r => `
                    <div class="bg-gray-950/80 border border-gray-800 p-3.5 rounded-xl space-y-1.5 text-xs">
                        <div class="flex items-center justify-between">
                            <div class="flex items-center gap-2">
                                <span class="font-mono font-bold text-purple-400 bg-purple-950/60 px-2 py-0.5 rounded border border-purple-800/60">${{r.id}}</span>
                                <span class="font-bold text-gray-200">${{escapeHtml(r.name || '')}}</span>
                                <span class="text-[10px] bg-gray-800 text-gray-400 px-1.5 py-0.5 rounded">${{r.category || ''}}</span>
                            </div>
                            <span class="text-[10px] px-2 py-0.5 rounded font-mono ${{r.action === 'REJECT' ? 'bg-red-950 text-red-300 border border-red-800' : 'bg-amber-950 text-amber-300 border border-amber-800'}}">${{r.action}}</span>
                        </div>
                        <p class="text-gray-400 text-xs">${{escapeHtml(r.description || '')}}</p>
                        <div class="bg-gray-900/60 p-2 rounded text-[11px] font-mono text-gray-300 border border-gray-800">
                            <span class="text-gray-500">檢驗條件：</span>${{escapeHtml(JSON.stringify(r.condition || {{}}))}}
                        </div>
                    </div>
                `).join('');
            }}

            {hq_script_js}

            // 啟動與自動輪詢 (每 2.5 秒)
            fetchDashboardData();
            loadHqOverview();
            setInterval(fetchDashboardData, 2500);
        </script>
    </body>
    </html>
    """
    return html_content

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
