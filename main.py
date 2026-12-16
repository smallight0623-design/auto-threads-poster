import os
import sys
import json
import argparse
import datetime
import asyncio

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

from reddit_scraper import fetch_top_reddit_posts
from threads_scraper import fetch_top_threads_posts, fetch_threads_user_posts
from x_scraper import fetch_top_x_tweets, fetch_x_user_tweets
from bahamut_scraper import fetch_top_bahamut_posts
from twitch_scraper import fetch_top_twitch_clips, fetch_twitch_user_clips
from youtube_scraper import fetch_top_youtube_videos, fetch_youtube_channel_videos
from fb_source_scraper import fetch_top_facebook_posts
from ai_engine import call_ai_proxy, select_best_post_material, detect_future_events, split_post_for_threads, rewrite_viral_post_preserving_meaning
from media_handler import download_media
from threads_playwright import post_to_threads, like_comments_on_own_posts
from facebook_playwright import post_to_facebook
import account_manager
import content_queue

ACTIVE_RUNNING_ACCOUNTS = set()

async def run_patrol_task(acc_id: str, account: dict):
    """執行自家貼文留言自動點讚 ＋ 自動巡航獲客留言 ＋ 每日衝浪學習回報"""
    ran_learning_today = False
    is_threads = account.get("target_platform", "Threads").lower() == "threads"

    # 1. 每日高強度衝浪學習一次並推播報告至 Discord
    if is_threads:
        try:
            import threads_learner
            if threads_learner.should_run_daily_learning(acc_id):
                print(f"\n📚 [{acc_id}] 啟動今日 Threads 高強度衝浪學習並回報 Discord...")
                learn_res = await threads_learner.run_daily_threads_learning(acc_id, notify_discord=True)
                ran_learning_today = True
                if learn_res.get("session_invalid"):
                    print(f"🚨 [{acc_id}] Session 失效熔斷，取消後續自家點讚與海巡以保護帳號！")
                    return
                print(f"[{acc_id}] 📚 今日學習完成 (Discord 推播: {learn_res.get('discord_notified')})")
        except Exception as e:
            print(f"⚠️ [{acc_id}] Threads 每日學習執行異常: {e}")

    # 2. 自家貼文底下留言自動點讚 (平時巡最近 5 篇；每日學習時深層巡檢最多 25 篇)
    if is_threads and account.get("auto_like_own_comments", True):
        try:
            session_path = account_manager.get_account_session_path(acc_id)
            acc_name = account.get("name", "")
            username = acc_name.split("@")[-1].split()[0].strip() if "@" in acc_name else acc_name.split()[0].strip()
            if session_path and username:
                sweep_limit = 25 if ran_learning_today else 5
                like_res = await like_comments_on_own_posts(acc_id, username, session_path, max_posts=sweep_limit)
                if isinstance(like_res, dict) and like_res.get("session_invalid"):
                    print(f"🚨 [{acc_id}] 自家護航偵測到 Session 失效，熔斷取消後續海巡！")
                    return
        except Exception as e:
            print(f"⚠️ [{acc_id}] 自家貼文留言點讚異常: {e}")

    # 3. 外部海巡獲客留言 (AI 社群推銷員)
    if account.get("comment_agent_enabled", True):
        try:
            import threads_commenter
            max_cmt = int(account.get("comment_single_limit") or 2)
            print(f"\n💬 [{acc_id}] 啟動 Threads 自動巡航獲客留言 (單次上限: {max_cmt} 則)...")
            patrol_res = await threads_commenter.run_threads_patrol_async(acc_id, max_comments=max_cmt)
            comments_sent = patrol_res.get("commented_count", 0)
            print(f"[{acc_id}] 🎯 Threads 海巡獲客週期完成：成功發布 {comments_sent} 則留言")
        except Exception as e:
            print(f"⚠️ [{acc_id}] Threads 海巡獲客執行異常: {e}")

async def run_for_account(acc_id: str, is_fast_track: bool = False):
    """專門為指定的社群帳號工作台執行一次搬運與發布"""
    if acc_id in ACTIVE_RUNNING_ACCOUNTS:
        print(f"⚠️ 帳號工作台 [{acc_id}] 目前已有執行中的發布任務，自動忽略重複觸發！")
        return False

    ACTIVE_RUNNING_ACCOUNTS.add(acc_id)
    try:
        return await _run_for_account_internal(acc_id, is_fast_track=is_fast_track)
    finally:
        ACTIVE_RUNNING_ACCOUNTS.discard(acc_id)

async def _run_for_account_internal(acc_id: str, is_fast_track: bool = False):
    account = account_manager.get_account(acc_id)
    if not account:
        print(f"❌ 找不到帳號 ID: {acc_id}")
        return False

    if is_fast_track and not account_manager.is_fast_track_allowed(acc_id):
        print(f"[{acc_id}][Fast-Track] 距離上次發布未滿安全冷卻期，跳過此次快速巡航以防風控。")
        return True

    acc_name = account.get("name", acc_id)
    target_platform = account.get("target_platform", "Threads")
    source_platform = account.get("source_platform", "Reddit")
    discovery_mode = account.get("discovery_mode", "rising")
    game_name = account.get("game_name", "遊戲")
    subreddit = account.get("subreddit", "MonsterHunter")
    min_upvotes = int(account.get("min_upvotes", 100))
    campaign_status = account.get("campaign_status") or {}

    # 跨平台搬運互斥原則：如果發布目標是 Threads，絕不從 Threads 搬運；若目標是 Facebook，絕不從 Facebook 搬運
    if target_platform.lower() == "threads" and source_platform.lower() == "threads":
        source_platform = "Reddit"
    elif target_platform.lower() == "facebook" and source_platform.lower() == "facebook":
        source_platform = "Reddit"

    print(f"\n==================================================")
    print(f"🚀 開始執行帳號工作台：【{acc_name}】 (ID: {acc_id})")
    print(f"🎯 目標平台：{target_platform} ｜ 📡 來源雷達：{source_platform} ({discovery_mode})")
    print(f"==================================================")

    # 分流一：Instagram 官方 Graph API 賣場模式 (固定格式發帳號文 ＋ 自動回留言與私訊)
    if target_platform.lower() == "instagram":
        import ig_manager
        res = ig_manager.run_ig_cycle(acc_id)
        if res.get("success"):
            account_manager.update_account_status(acc_id, "IG 營運完成", f"留言回覆 {res.get('replied_comments', 0)} 則，私訊回覆 {res.get('replied_dms', 0)} 則", state="SUCCESS")
        return True

    # 分流二：Facebook 商業社團模式 (上週熱門時段分析 ＋ 每日隨機 4 次社團發文 ＋ 留言私訊回覆)
    if target_platform.lower() == "facebook" and (account.get("commerce_mode") or account.get("target_fb_groups")):
        import fb_responder
        res = await fb_responder.run_fb_commerce_cycle(acc_id)
        if res.get("success"):
            account_manager.update_account_status(acc_id, "FB 營運完成", f"社團發文={res.get('group_posted')}, 社團回文={res.get('group_comments_replied', 0)}, 社團海巡={res.get('group_patrol_commented', 0)}, 個人私訊={res.get('personal_dms_replied', 0)}", state="SUCCESS")
        return True

    account_manager.update_account_status(acc_id, "初始化", f"正在檢查 {target_platform} Session 與工作台設定...")

    session_path = account_manager.get_account_session_path(acc_id)
    if not session_path:
        err = Exception(f"此工作台尚未設定或匯入 {target_platform} Cookie Session，請先在主控台貼入 Session！")
        account_manager.record_account_error(acc_id, "Session 檢查", err)
        return False

    global_settings = account_manager.get_global_settings()
    ai_config = {
        "AI_BASE_URL": global_settings.get("AI_BASE_URL"),
        "AI_API_KEY": global_settings.get("AI_API_KEY"),
        "AI_MODEL": global_settings.get("AI_MODEL"),
        "TARGET_REGION": account.get("target_region", "台灣 (繁體中文)"),
        "GAME_NAME": game_name,
        "CUSTOM_TAGS": account.get("custom_tags", "")
    }

    # 1. 跨平台多來源雷達監控階段 (支援「僅限指定頭部帳號」精選模式 curated_only)
    raw_posts = []
    source_platforms = account.get("source_platforms") or [account.get("source_platform", "Reddit")]
    curated_only = bool(account.get("curated_only", False))
    curated_sources = account.get("curated_sources") or {}
    audience_profile = {
        "preferred_topics": account.get("preferred_topics") or account.get("comment_keywords") or [game_name]
    }

    for src in source_platforms:
        src_name = src.strip()
        p_list = []
        try:
            if src_name.lower() == "threads":
                th_handles = curated_sources.get("threads_handles") or []
                if th_handles:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在抓取指定 Threads 頭部帳號 ({len(th_handles)} 個)...")
                    p_list = await fetch_threads_user_posts(th_handles, min_likes=min_upvotes, session_file=session_path)
                elif not curated_only:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描 Threads [{game_name}] 爆文 (門檻 {min_upvotes} 讚)...")
                    p_list = await fetch_top_threads_posts(game_name, min_likes=min_upvotes, session_file=session_path)
                else:
                    print(f"[{acc_id}] ⏭️ curated_only 已開啟且尚未設定 threads_handles，略過 Threads 泛搜尋")

            elif "x" in src_name.lower() or "twitter" in src_name.lower():
                x_threshold = int(account["x_min_likes"]) if account.get("x_min_likes") is not None else min(int(min_upvotes or 100), 15)
                x_session = os.path.join(os.path.dirname(session_path), "x_session.json") if session_path else "x_session.json"
                if not os.path.exists(x_session) and os.path.exists("x_session.json"):
                    x_session = "x_session.json"
                x_handles = curated_sources.get("x_handles") or []
                if x_handles:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在抓取指定 X 頭部帳號 ({len(x_handles)} 個)...")
                    p_list = await fetch_x_user_tweets(x_handles, min_likes=x_threshold, session_file=x_session)
                elif not curated_only:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描 X (Twitter) [{game_name}] 熱門圖文推文 (門檻 {x_threshold} 讚)...")
                    p_list = await fetch_top_x_tweets(game_name, min_likes=x_threshold, session_file=x_session, sort_recent=False)
                else:
                    print(f"[{acc_id}] ⏭️ curated_only 已開啟且尚未設定 x_handles，略過 X 泛搜尋")

            elif "巴哈" in src_name or "bahamut" in src_name.lower():
                baha_threshold = int(account["bahamut_min_gp"]) if account.get("bahamut_min_gp") is not None else min(int(min_upvotes or 100), 5)
                baha_boards = curated_sources.get("bahamut_boards") or []
                if baha_boards:
                    for brd in baha_boards:
                        account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描巴哈姆特指定版塊 [bsn={brd}] (門檻 {baha_threshold} GP)...")
                        p_list.extend(await fetch_top_bahamut_posts(str(brd), min_gp=baha_threshold))
                elif not curated_only:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描巴哈姆特哈啦板 [{game_name}] 本土爆文 (門檻 {baha_threshold} GP)...")
                    p_list = await fetch_top_bahamut_posts(subreddit or game_name, min_gp=baha_threshold)
                else:
                    print(f"[{acc_id}] ⏭️ curated_only 已開啟且尚未設定 bahamut_boards，略過巴哈姆特")

            elif "twitch" in src_name.lower():
                twitch_threshold = min(int(min_upvotes or 100), 20)
                twitch_channels = curated_sources.get("twitch_channels") or []
                if twitch_channels:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在抓取指定 Twitch 頭部實況主 ({len(twitch_channels)} 個)...")
                    p_list = fetch_twitch_user_clips(twitch_channels, min_views=twitch_threshold)
                elif not curated_only:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描 Twitch 熱門短片 [{game_name}] (門檻 {twitch_threshold} 觀看)...")
                    p_list = fetch_top_twitch_clips(game_name, min_views=twitch_threshold)
                else:
                    print(f"[{acc_id}] ⏭️ curated_only 已開啟且尚未設定 twitch_channels，略過 Twitch 泛搜尋")

            elif "youtube" in src_name.lower() or "yt" == src_name.lower():
                yt_threshold = max(int(account.get("youtube_min_views") or 3000), 1000)
                yt_channels = curated_sources.get("youtube_channels") or []
                if yt_channels:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在抓取指定 YouTube 頭部頻道 ({len(yt_channels)} 個)...")
                    p_list = fetch_youtube_channel_videos(yt_channels, min_views=yt_threshold)
                elif not curated_only:
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描 YouTube 熱門短片 [{game_name}] (門檻 {yt_threshold} 觀看)...")
                    p_list = fetch_top_youtube_videos(game_name, min_views=yt_threshold, limit=8)
                else:
                    print(f"[{acc_id}] ⏭️ curated_only 已開啟且尚未設定 youtube_channels，略過 YouTube 泛搜尋")

            elif "facebook" in src_name.lower() or "fb" == src_name.lower():
                fb_targets = curated_sources.get("fb_targets") or account.get("source_fb_targets") or []
                if fb_targets:
                    fb_min_likes = int(account.get("fb_source_min_likes") or 0)
                    fb_sess = os.path.join(os.path.dirname(session_path), "facebook_session.json") if session_path else "facebook_session.json"
                    account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描指定 Facebook 來源 ({len(fb_targets)} 個社團/粉專)...")
                    p_list = await fetch_top_facebook_posts(fb_targets, session_file=fb_sess, limit=8, min_likes=fb_min_likes)

            else: # 預設 Reddit
                reddit_subs = curated_sources.get("reddit_subreddits") or ([] if curated_only else [subreddit])
                if reddit_subs:
                    mode_desc = "潛力榜 (Rising)" if discovery_mode == "rising" else "熱門榜 (Hot)"
                    for sub in reddit_subs:
                        account_manager.update_account_status(acc_id, "雷達掃描", f"正在掃描 Reddit r/{sub} {mode_desc} (門檻 {min_upvotes} 讚)...")
                        p_list.extend(await fetch_top_reddit_posts(sub, min_upvotes=min_upvotes, sort_type=discovery_mode))
                elif curated_only:
                    print(f"[{acc_id}] ⏭️ curated_only 已開啟且尚未設定 reddit_subreddits，略過 Reddit")

            for p in p_list:
                p.setdefault("source_platform", src_name)
                if curated_only and p.get("author_handle"):
                    p["is_curated_source"] = True
                raw_posts.append(p)
        except Exception as e:
            print(f"[{acc_id}] 來源平台 {src_name} 抓取警告: {e}")

    # 1.5 執行 24H 官網/競品變動監控 (Changedetection 思路：有變化時自動通知 Discord 並納入高優先情報)
    if target_platform.lower() == "threads" and account.get("enable_change_monitor", True):
        try:
            import change_monitor
            cm_res = change_monitor.run_change_monitor_check(notify_discord=True)
            for ch in cm_res.get("changes", []):
                raw_posts.append({
                    "id": f"cm_{ch['id']}_{ch.get('detected_at', '')[:10].replace('-', '')}",
                    "title": f"官方公告／情報更新：{ch['name']}",
                    "full_content": f"{ch['name']} 最新更新重點：\n{ch['summary']}\n詳情來源：{ch['url']}",
                    "upvotes": 500,
                    "media_type": "TEXT",
                    "media_url": None,
                    "permalink": ch["url"],
                    "is_priority_guide": True,
                    "is_curated_source": True,
                    "author_handle": ch["name"],
                    "source_platform": "變動監控雷達",
                })
        except Exception as cme:
            print(f"[{acc_id}] 變動監控檢查略過: {cme}")


    # 2. 去重檢查與破裂級爆款過濾 (雙重校驗：帳號發布歷史 + 全局一週去重緩存)
    history = set(account_manager.get_account_history(acc_id))
    available_candidates = [p for p in raw_posts if p["id"] not in history and not content_queue.is_already_posted(p["id"])]

    if is_fast_track:
        fast_threshold = int(account.get("fast_track_min_upvotes") or 300)
        available_candidates = [p for p in available_candidates if p.get("upvotes", 0) >= fast_threshold]
        if not available_candidates:
            print(f"[{acc_id}][Fast-Track] 未發現超過破裂級門檻 (≥{fast_threshold} 讚) 之爆款，維持原定巡航排程。")
            return True
        print(f"🚨 [{acc_id}][Fast-Track] 發現 {len(available_candidates)} 篇破裂級超速爆文！打破常規排程提前插隊發布！")

    passed_candidates = []
    if available_candidates:
        # 3. 規則庫透明篩選與例外標註 (Rule Engine - 燈塔二)
        import rule_engine
        account_manager.update_account_status(acc_id, "規則篩選", f"正在依據 rules.json 審查 {len(available_candidates)} 篇候選貼文...")
        passed_candidates, rejected_candidates, exception_candidates = rule_engine.filter_candidates(available_candidates)

        if passed_candidates:
            added_count = content_queue.enqueue_candidates(passed_candidates, set(history), audience_profile=audience_profile)
            print(f"[{acc_id}] 📥 已將 {added_count} 篇精選素材匯入蓄水池 (目前庫存: {len(content_queue.load_queue())} 篇)")
    else:
        print(f"[{acc_id}] ℹ️ 本次來源平台暫無全新未發布貼文，將檢查 7 天冷卻爆文與蓄水池儲備。")

    # 3.5 檢查 Threads 7 天冷卻爆款倉庫 (Pillar 4)：期滿者改寫文案（意思不變、圖片/影片不變）並送入蓄水池
    if target_platform.lower() == "threads" and not is_fast_track:
        try:
            import threads_viral_vault
            matured_vault_items = threads_viral_vault.get_matured_vault_posts(acc_id, limit=2)
            for mv in matured_vault_items:
                repost_cand_id = f"repost_{mv['id']}"
                if repost_cand_id in history or content_queue.is_already_posted(repost_cand_id):
                    threads_viral_vault.mark_vault_post_status(acc_id, mv["id"], "reposted")
                    continue
                rewritten = rewrite_viral_post_preserving_meaning(mv["original_text"], ai_config)
                v_cand = threads_viral_vault.build_queue_candidate_from_vault(mv, rewritten)
                added_v = content_queue.enqueue_candidates([v_cand], set(history), audience_profile=audience_profile)
                if added_v > 0:
                    threads_viral_vault.mark_vault_post_status(acc_id, mv["id"], "queued")
                    print(f"♻️ [Viral Vault] 7 天冷卻期滿爆款已換寫文案並進入蓄水池: {mv['id']}")
        except Exception as ve:
            print(f"⚠️ [{acc_id}] 檢查 7 天爆文冷卻庫異常: {ve}")

    # 4. 時段＋受眾智慧選品：依台灣時段與受眾匹配分從蓄水池挑選最佳素材
    candidate = content_queue.pop_next_post_for_slot(audience_profile=audience_profile)
    if not candidate:
        if passed_candidates:
            candidate = passed_candidates[0]
        else:
            msg = "素材庫與當前候選均無可用素材，等待下一次巡航。"
            print(f"[{acc_id}] ⚠️ {msg}")
            account_manager.update_account_status(acc_id, "完成", msg, state="SUCCESS")
            account_manager.mark_account_run_completed(acc_id)
            if account.get("comment_agent_enabled", True) and not is_fast_track:
                await run_patrol_task(acc_id, account)
            return True

    # 立即預約鎖定候選貼文至歷史清單，杜絕任何重複發布可能
    account_manager.add_account_history(acc_id, candidate["id"])
    content_queue.record_posted_id(candidate["id"])

    prio_tag = " [🔥 建設性攻略/實用乾貨]" if candidate.get("is_priority_guide") else ""
    account_manager.update_account_status(acc_id, "鎖定目標", f"鎖定 [{candidate.get('source_platform')}]{prio_tag}：{candidate['title'][:35]}... (👍 {candidate['upvotes']})")

    # 4. 文案準備：若為 7 天冷卻倉庫預先重寫文案則直接沿用，否則執行 AI 道地翻譯
    try:
        if candidate.get("prewritten_text"):
            account_manager.update_account_status(acc_id, "爆款改寫", "已採用 7 天冷卻期滿重寫文案（保持原意、原圖/原片不變）...")
            localized_text = candidate["prewritten_text"]
        else:
            account_manager.update_account_status(acc_id, "AI 道地翻譯", f"傳送至 AI 執行 1:1 忠實翻譯，目標語言：【{account.get('target_region')}】...")
            raw_text = candidate.get("full_content") or candidate.get("title")
            localized_text = call_ai_proxy(raw_text, ai_config)
    except Exception as e:
        account_manager.record_account_error(acc_id, "AI 翻譯階段 (AI Brain Proxy)", e)
        return False

    # 智慧長文分段：主內文 + 留言區續篇
    main_text, comment_text = split_post_for_threads(localized_text)

    # 4. 媒體下載階段 (若冷卻庫已保留本地圖影檔，直接沿用原檔不變)
    media_path = None
    local_candidate_media = candidate.get("local_media_path")
    if local_candidate_media and os.path.exists(local_candidate_media):
        media_path = os.path.abspath(local_candidate_media)
        print(f"🖼️ [原圖/原片沿用] 直接使用 7 天冷卻倉庫保存之原檔: {media_path}")
    elif candidate.get("media_type") in ["IMAGE", "VIDEO"] and candidate.get("media_url"):
        try:
            account_manager.update_account_status(acc_id, "媒體處理", f"偵測到 {candidate['media_type']} 媒體，下載並轉碼...")
            media_path = download_media(candidate["media_type"], candidate["media_url"], candidate["id"])
        except Exception as e:
            account_manager.record_account_error(acc_id, "媒體下載與音影合成階段 (Media Downloader)", e)
            return False

    # 5. Playwright 發布階段 (分流 Threads 與 Facebook，Threads 支援長文留言續篇)
    try:
        if target_platform.lower() == "facebook":
            account_manager.update_account_status(acc_id, "Facebook 發布", "啟動 Playwright 載入 Facebook Session 並自動發布至動態牆...")
            await post_to_facebook(main_text, media_path, session_file=session_path)
        else:
            account_manager.update_account_status(acc_id, "Threads 發布", "啟動 Playwright 載入 Threads Session 並自動發布至 Threads...")
            await post_to_threads(main_text, media_path, session_file=session_path, comment_text=comment_text)
    except Exception as e:
        account_manager.record_account_error(acc_id, f"Playwright 自動發布階段 ({target_platform} Publisher)", e)
        if "SessionInvalidatedError" in type(e).__name__ or "熔斷" in str(e):
            account_manager.update_account_status(acc_id, "⚠️ 需重新登入", "偵測到 Session 失效，已自動熔斷保護，請前往總部網站重登！", state="ERROR")
        return False

    # 成功寫入去重歷史、更新 7 天爆款重發狀態、成效情報日誌並推算下一次巡航時間
    if candidate.get("is_vault_repost") and candidate.get("vault_id"):
        try:
            import threads_viral_vault
            threads_viral_vault.mark_vault_post_status(acc_id, candidate["vault_id"], "reposted")
        except Exception:
            pass
    account_manager.add_account_history(acc_id, candidate["id"])
    content_queue.record_posted_id(candidate["id"])
    account_manager.log_post_analytics(acc_id, {
        "acc_id": acc_id,
        "acc_name": acc_name,
        "post_id": candidate["id"],
        "title": candidate.get("title", ""),
        "source_platform": candidate.get("source_platform", ""),
        "target_platform": target_platform,
        "upvotes": candidate.get("upvotes", 0),
        "media_type": candidate.get("media_type", "TEXT"),
        "curation_reason": candidate.get("curation_reason", ""),
        "is_fast_track": is_fast_track,
        "campaign_phase": campaign_status.get("phase", "CRUISE")
    })
    account_manager.mark_account_run_completed(acc_id)
    track_badge = " [🚨爆款自主插隊]" if is_fast_track else ""
    account_manager.update_account_status(acc_id, "發布成功", f"貼文 [{candidate['id']}]{track_badge} 已順利同步至 {target_platform}！", state="SUCCESS")
    print(f"🎉 帳號【{acc_name}】在 {target_platform}{track_badge} 任務圓滿完成！")

    # 6. 自動巡航獲客留言 (AI 社群推銷員)
    if account.get("comment_agent_enabled", True) and not is_fast_track:
        await run_patrol_task(acc_id, account)

    return True

async def main():
    parser = argparse.ArgumentParser(description="多帳號熱文自動搬運系統")
    parser.add_argument("--account", type=str, help="指定單一帳號 ID 執行發布")
    parser.add_argument("--all", action="store_true", help="依序執行所有啟用的帳號工作台")
    parser.add_argument("--fast-track", action="store_true", help="以破裂級爆款自主插隊模式掃描執行")
    parser.add_argument("--patrol", action="store_true", help="執行指定帳號的 Threads 留言區海巡獲客")
    parser.add_argument("--learn", action="store_true", help="執行指定帳號的 Threads 高強度衝浪學習並回報 Discord")
    parser.add_argument("--check-fb", action="store_true", help="唯讀驗證 FACEBOOK_SESSION_DATA 與目標社團在目前 IP 是否有效")
    args = parser.parse_args()

    if args.check_fb:
        import facebook_playwright
        fb_acc = account_manager.get_account("acc_fb_groups") or {}
        sess_path = account_manager.materialize_session_file(
            os.path.join("accounts", "acc_fb_groups", "facebook_session.json"),
            "FACEBOOK_SESSION_DATA",
            "facebook_session.json"
        )
        if not sess_path or not os.path.exists(sess_path):
            print("❌ 找不到有效 Facebook Session！")
            return
        ua = fb_acc.get("user_agent") or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
        groups = fb_acc.get("target_fb_groups") or []
        async_pw, use_pr = facebook_playwright.get_fb_async_playwright()
        print(f"🌐 [FB Check] 引擎={'Patchright' if use_pr else 'Playwright'} | Proxy={'已掛載台灣代理' if facebook_playwright.get_fb_proxy_config() else '未使用 Proxy'}")
        async with async_pw() as p:
            browser, _ctx, page = await facebook_playwright.open_fb_browser_context(
                p, session_file=sess_path, is_headless=True, user_agent=ua, use_patchright=use_pr
            )
            await page.goto("https://www.facebook.com/me", wait_until="domcontentloaded", timeout=25000)
            await asyncio.sleep(3)
            title = await page.title()
            body_snip = await page.evaluate("() => (document.body.innerText || '').replace(/\\s+/g, ' ').slice(0, 260)")
            is_ok = ("login" not in page.url) and ("checkpoint" not in page.url) and ("recover" not in page.url)
            print(f"FB_CHECK_ME_URL={page.url}")
            print(f"FB_CHECK_TITLE={title}")
            print(f"FB_CHECK_ACTIVE={is_ok}")
            print(f"FB_CHECK_SNIPPET={body_snip[:180]}")
            for g in groups:
                await page.goto(g, wait_until="domcontentloaded", timeout=25000)
                await asyncio.sleep(2.5)
                btns = await page.evaluate("() => Array.from(document.querySelectorAll('div[role=\"button\"]')).map(b => (b.innerText||'').trim()).filter(t => t && t.length < 35).slice(0, 12)")
                print(f"FB_GROUP_CHECK {g} -> url={page.url} | btns={btns}")
            await browser.close()
        return

    if args.learn:
        import threads_learner
        target_acc = args.account or "acc_primary"
        print(f"📚 [Main CLI] 啟動帳號【{target_acc}】Threads 每日衝浪學習與 Discord 推播...")
        res = await threads_learner.run_daily_threads_learning(target_acc, notify_discord=True)
        print("學習結果:", json.dumps(res, ensure_ascii=False, indent=2))
        return

    if args.patrol:
        import threads_commenter
        target_acc = args.account or "acc_primary"
        print(f"💬 [Main CLI] 啟動帳號【{target_acc}】Threads 海巡獲客留言...")
        res = await threads_commenter.run_threads_patrol_async(target_acc)
        print("海巡結果:", json.dumps(res, ensure_ascii=False, indent=2))
        return

    if args.account:
        await run_for_account(args.account, is_fast_track=args.fast_track)
    else:
        # 預設執行所有已啟用的帳號
        accounts = account_manager.get_accounts()
        enabled_accounts = [a for a in accounts if a.get("enabled", True)]
        
        if not enabled_accounts:
            print("目前沒有已啟用的帳號工作台需要執行。")
            return

        print(f"共發現 {len(enabled_accounts)} 個已啟用的帳號工作台，開始批次排隊執行...")
        for acc in enabled_accounts:
            await run_for_account(acc["id"], is_fast_track=args.fast_track)
            await asyncio.sleep(3)

if __name__ == "__main__":
    asyncio.run(main())
