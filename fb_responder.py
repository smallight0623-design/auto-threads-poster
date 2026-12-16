import os
import sys
import json
import time
import random
import hashlib
import datetime
import asyncio
import requests
import account_manager
import ai_engine
import ig_manager
import fb_analytics
import facebook_playwright

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GRAPH_API_BASE = "https://graph.facebook.com/v21.0"


def _load_state(acc_id: str, filename: str, default):
    acc_dir = os.path.join(BASE_DIR, "accounts", acc_id)
    os.makedirs(acc_dir, exist_ok=True)
    fpath = os.path.join(acc_dir, filename)
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_state(acc_id: str, filename: str, data):
    acc_dir = os.path.join(BASE_DIR, "accounts", acc_id)
    os.makedirs(acc_dir, exist_ok=True)
    fpath = os.path.join(acc_dir, filename)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def reply_fb_page_comments_and_dms(acc_id: str, acc: dict, products: list, config: dict) -> dict:
    """
    透過 Meta Page Graph API 自動回覆 FB 粉專貼文留言與 Messenger 私訊（完全免費、零鎖號風險）。
    需設定 FB_PAGE_ACCESS_TOKEN 與 FB_PAGE_ID。
    """
    page_token = (os.getenv("FB_PAGE_ACCESS_TOKEN") or acc.get("fb_page_access_token") or "").strip()
    page_id = (os.getenv("FB_PAGE_ID") or acc.get("fb_page_id") or "").strip()
    if not page_token or not page_id:
        return {"skipped": True, "comments_replied": 0, "dms_replied": 0}

    replied_cmts = _load_state(acc_id, "fb_replied_comments.json", {})
    dm_state = _load_state(acc_id, "fb_dm_history.json", {"replied_msg_ids": [], "threads": {}})
    replied_msg_ids = set(dm_state.get("replied_msg_ids", []))
    cmt_count = 0
    dm_count = 0

    # 1. 粉專近期貼文留言回覆
    feed_res = requests.get(
        f"{GRAPH_API_BASE}/{page_id}/posts",
        params={"fields": "id,message", "limit": 10, "access_token": page_token},
        timeout=20
    )
    if feed_res.status_code == 200:
        for post in feed_res.json().get("data", []):
            p_id = post.get("id")
            c_res = requests.get(
                f"{GRAPH_API_BASE}/{p_id}/comments",
                params={"fields": "id,message,from", "limit": 20, "access_token": page_token},
                timeout=15
            )
            if c_res.status_code != 200:
                continue
            for cmt in c_res.json().get("data", []):
                c_id = cmt.get("id")
                from_id = (cmt.get("from") or {}).get("id", "")
                msg = (cmt.get("message") or "").strip()
                if not c_id or c_id in replied_cmts or from_id == page_id or not msg:
                    continue
                reply = ai_engine.generate_sales_support_reply("Facebook 粉專留言", msg, products, config)
                if not reply:
                    continue
                post_r = requests.post(
                    f"{GRAPH_API_BASE}/{c_id}/comments",
                    data={"message": reply, "access_token": page_token},
                    timeout=15
                )
                if post_r.status_code == 200:
                    cmt_count += 1
                    replied_cmts[c_id] = {"user_text": msg, "reply_text": reply, "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    # 2. 粉專 Messenger 私訊回覆
    conv_res = requests.get(
        f"{GRAPH_API_BASE}/{page_id}/conversations",
        params={"fields": "id,participants,messages{id,message,from,created_time}", "limit": 15, "access_token": page_token},
        timeout=20
    )
    if conv_res.status_code == 200:
        for conv in conv_res.json().get("data", []):
            msgs = (conv.get("messages") or {}).get("data", [])
            if not msgs:
                continue
            latest = msgs[0]
            m_id = latest.get("id")
            sender_id = (latest.get("from") or {}).get("id", "")
            msg_text = (latest.get("message") or "").strip()
            if not m_id or not sender_id or sender_id == page_id or m_id in replied_msg_ids or not msg_text:
                continue

            conv_id = conv.get("id", sender_id)
            past = dm_state.get("threads", {}).get(conv_id, [])
            reply = ai_engine.generate_sales_support_reply("Facebook Messenger 私訊", msg_text, products, config, conversation_history=past)
            if not reply:
                continue

            send_res = requests.post(
                f"{GRAPH_API_BASE}/me/messages",
                json={"recipient": {"id": sender_id}, "message": {"text": reply}},
                params={"access_token": page_token},
                timeout=15
            )
            if send_res.status_code == 200:
                dm_count += 1
                replied_msg_ids.add(m_id)
                past.append({"role": "buyer", "text": msg_text})
                past.append({"role": "seller", "text": reply})
                dm_state.setdefault("threads", {})[conv_id] = past[-10:]

    _save_state(acc_id, "fb_replied_comments.json", replied_cmts)
    dm_state["replied_msg_ids"] = list(replied_msg_ids)[-500:]
    _save_state(acc_id, "fb_dm_history.json", dm_state)
    return {"skipped": False, "comments_replied": cmt_count, "dms_replied": dm_count}


async def _launch_fb_context(playwright, resolved_session: str):
    _async_pw, use_pr = facebook_playwright.get_fb_async_playwright()
    return await facebook_playwright.open_fb_browser_context(
        playwright, session_file=resolved_session, is_headless=True, use_patchright=use_pr
    )


async def _submit_fb_comment(page, reply_text: str) -> bool:
    """在 FB 貼文頁尋找留言輸入框並擬真送出留言（相容繁體中文 / 英文 / 印尼文）"""
    cmt_box = page.locator(
        "div[role='textbox'][aria-label*='留言'], "
        "div[role='textbox'][aria-label*='寫下公開留言'], "
        "div[role='textbox'][aria-label*='comment' i], "
        "div[role='textbox'][aria-label*='komentar' i]"
    ).first
    if await cmt_box.count() == 0:
        return False
    await cmt_box.scroll_into_view_if_needed()
    await cmt_box.click()
    await page.keyboard.type(reply_text, delay=20)
    await page.keyboard.press("Enter")
    await asyncio.sleep(2.5)
    return True


async def _submit_reply_under_fb_comment(page, comment_index: int, reply_text: str) -> bool:
    """
    先嘗試點擊目標留言 (div[role='article'] nth(comment_index)) 底下專屬的「回覆 / Reply」按鈕，
    在該買家留言的子串輸入框送出簡短回覆；若找不到子回覆按鈕，再退回貼文通用留言框。
    """
    try:
        comment_el = page.locator("div[role='article']").nth(comment_index)
        if await comment_el.count() > 0:
            await comment_el.scroll_into_view_if_needed()
            reply_btn = comment_el.locator(
                "div[role='button']:has-text('回覆'), "
                "div[role='button']:has-text('Reply'), "
                "span[role='button']:has-text('回覆'), "
                "span:text-is('回覆'), "
                "span:text-is('Reply')"
            ).first
            if await reply_btn.count() > 0:
                await reply_btn.click(force=True, timeout=4000)
                await asyncio.sleep(1.5)
                # 點擊「回覆」後焦點通常已直接進入該留言專屬的 inline textbox
                focused_ok = await page.evaluate(r'''() => {
                    const active = document.activeElement;
                    return !!(active && (active.getAttribute('role') === 'textbox' || active.isContentEditable));
                }''')
                if focused_ok:
                    await page.keyboard.type(reply_text, delay=20)
                    await page.keyboard.press("Enter")
                    await asyncio.sleep(2.5)
                    return True

                # 若焦點沒自動進去，定位頁面上新出現的回覆輸入框
                sub_box = page.locator(
                    "div[role='textbox'][aria-label*='回覆'], "
                    "div[role='textbox'][aria-label*='Reply' i]"
                ).last
                if await sub_box.count() > 0:
                    await sub_box.click(force=True, timeout=3000)
                    await page.keyboard.type(reply_text, delay=20)
                    await page.keyboard.press("Enter")
                    await asyncio.sleep(2.5)
                    return True
    except Exception as sub_e:
        print(f"⚠️ [FB 子串回覆] 退回貼文通用回覆框: {sub_e}")

    return await _submit_fb_comment(page, reply_text)


async def reply_fb_group_comments_playwright(acc_id: str, session_file: str, products: list, config: dict, max_posts: int = 4) -> int:
    """
    巡檢近期在 FB 指定社團發出的賣場貼文底下留言（Playwright 瀏覽器）：
    - 擷取原貼文上下文 ＋ 整串留言脈絡（「吃上下文」）
    - 直接在買家留言底下按「回覆」送出簡短精準答覆
    """
    resolved_session = account_manager.materialize_session_file(
        session_file, "FACEBOOK_SESSION_DATA", "facebook_session.json"
    )
    if not resolved_session or not os.path.exists(resolved_session):
        return 0

    metrics = fb_analytics.load_fb_metrics(acc_id)
    target_permalinks = []
    seen = set()
    for m in reversed(metrics):
        plink = m.get("permalink", "")
        if plink and ("/posts/" in plink or "/permalink/" in plink) and plink not in seen:
            seen.add(plink)
            target_permalinks.append(plink)
        if len(target_permalinks) >= max_posts:
            break

    if not target_permalinks:
        return 0

    replied_cmts = _load_state(acc_id, "fb_replied_comments.json", {})
    replied_count = 0

    async_pw, _use_pr = facebook_playwright.get_fb_async_playwright()
    async with async_pw() as p:
        browser, _context, page = await _launch_fb_context(p, resolved_session)

        try:
            for plink in target_permalinks:
                try:
                    await page.goto(plink, wait_until="domcontentloaded", timeout=25000)
                    await asyncio.sleep(3)
                    if "login" in page.url:
                        break

                    # 同時擷取「主貼文上下文」與「所有底下留言」
                    thread_data = await page.evaluate(r'''() => {
                        const els = Array.from(document.querySelectorAll('div[role="article"]'));
                        const postText = els[0] ? (els[0].innerText || '').replace(/\s+/g, ' ').trim().slice(0, 600) : '';
                        const list = [];
                        for (let i = 1; i < Math.min(els.length, 15); i++) {
                            const txt = (els[i].innerText || '').replace(/\s+/g, ' ').trim();
                            if (txt.length >= 2 && txt.length < 280) {
                                list.push({ index: i, text: txt });
                            }
                        }
                        return { postText, comments: list };
                    }''')

                    post_text = thread_data.get("postText", "")
                    comments = thread_data.get("comments", [])
                    prior_sent_texts = [
                        v.get("reply_text", "")[:24]
                        for v in replied_cmts.values()
                        if v.get("permalink") == plink and v.get("reply_text")
                    ]

                    thread_history = []
                    for c in comments:
                        c_txt = c["text"]
                        # 避免把自己之前發出的回覆也當成買家新留言
                        if any(st and st in c_txt for st in prior_sent_texts):
                            thread_history.append({"role": "seller", "text": c_txt[:120]})
                            continue

                        c_hash = hashlib.md5(f"{plink}::{c_txt[:60]}".encode("utf-8")).hexdigest()[:16]
                        if c_hash in replied_cmts:
                            thread_history.append({"role": "buyer", "text": c_txt[:120]})
                            if replied_cmts[c_hash].get("reply_text"):
                                thread_history.append({"role": "seller", "text": replied_cmts[c_hash]["reply_text"]})
                            continue

                        reply = ai_engine.generate_sales_support_reply(
                            "Facebook 社團貼文留言",
                            c_txt,
                            products,
                            config,
                            conversation_history=thread_history,
                            post_context=post_text,
                            concise_mode=True
                        )
                        if not reply:
                            continue

                        if await _submit_reply_under_fb_comment(page, c["index"], reply):
                            replied_count += 1
                            replied_cmts[c_hash] = {
                                "permalink": plink,
                                "user_text": c_txt,
                                "reply_text": reply,
                                "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            }
                            try:
                                import hq_inbox
                                hq_inbox.notify_owner_handoff("Facebook 社團留言", "FB 社團買家", c_txt, reply)
                            except Exception:
                                pass
                            print(f"💬 [FB 留言下簡短回覆] {c_txt[:25]} ➔ {reply}")
                            break  # 每篇每輪最多回 1 則以維持擬真安全節奏
                except Exception as pe:
                    print(f"⚠️ [FB 社團留言巡檢] {plink} 例外: {pe}")
        finally:
            await browser.close()

    _save_state(acc_id, "fb_replied_comments.json", replied_cmts)
    return replied_count


async def patrol_fb_groups_playwright(
    acc_id: str,
    session_file: str,
    target_groups: list,
    products: list,
    config: dict,
    max_comments: int = 2,
    daily_limit: int = 6,
) -> int:
    """
    海巡目標 FB 遊戲買賣社團中的別人貼文：
    自動尋找徵號 / 求購 / 遊戲討論貼文並以 AI 真人口吻搭話聊天或推薦架上商品。
    """
    if not target_groups:
        return 0

    resolved_session = account_manager.materialize_session_file(
        session_file, "FACEBOOK_SESSION_DATA", "facebook_session.json"
    )
    if not resolved_session or not os.path.exists(resolved_session):
        return 0

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    state = _load_state(acc_id, "fb_patrol_history.json", {"commented": {}, "skipped_hashes": [], "daily_counts": {}})
    today_count = int(state.get("daily_counts", {}).get(today, 0))
    if today_count >= daily_limit:
        print(f"ℹ️ [FB 社團海巡] 今日海巡留言已達上限 ({today_count}/{daily_limit})，跳過本次海巡。")
        return 0

    commented = state.setdefault("commented", {})
    skipped_set = set(state.get("skipped_hashes", []))
    patrol_sent = 0

    # 輪替抽樣最多 2 個社團巡檢，分散單次行為風險
    groups_pool = list(target_groups)
    random.shuffle(groups_pool)
    groups_to_scan = groups_pool[:2]

    async_pw, _use_pr = facebook_playwright.get_fb_async_playwright()
    async with async_pw() as p:
        browser, _context, page = await _launch_fb_context(p, resolved_session)
        try:
            for g_url in groups_to_scan:
                if patrol_sent >= max_comments or today_count + patrol_sent >= daily_limit:
                    break
                try:
                    sep = "&" if "?" in g_url else "?"
                    chrono_url = g_url if "sorting_setting=" in g_url else f"{g_url}{sep}sorting_setting=CHRONOLOGICAL"
                    await page.goto(chrono_url, wait_until="domcontentloaded", timeout=28000)
                    await asyncio.sleep(3.5)
                    if "login" in page.url:
                        print("⚠️ [FB 社團海巡] Session 已導向登入頁，請更新本地 facebook_session.json。")
                        break

                    for _ in range(3):
                        await page.mouse.wheel(0, 1200)
                        await asyncio.sleep(2.0)

                    posts = await page.evaluate(r'''() => {
                        const out = [];
                        const seenLinks = new Set();
                        const feed = document.querySelector('div[role="feed"]');
                        const containers = feed
                            ? Array.from(feed.children)
                            : Array.from(document.querySelectorAll('div[role="article"]'));
                        for (const card of containers) {
                            const linkEl = card.querySelector('a[href*="/posts/"], a[href*="/permalink/"]');
                            if (!linkEl) continue;
                            const rawHref = (linkEl.href || '').split('?')[0];
                            if (!rawHref || seenLinks.has(rawHref)) continue;
                            const parts = Array.from(card.querySelectorAll('div[dir="auto"], span[dir="auto"]'))
                                .map(e => (e.innerText || '').trim())
                                .filter(t => t && t.length >= 4 && !/[\u034f\u200b]/.test(t) && !/^Facebook(\s+Facebook)*$/.test(t));
                            const uniq = Array.from(new Set(parts)).slice(0, 10);
                            const txt = uniq.join('\n').replace(/\s+/g, ' ').trim();
                            if (txt.length < 10 || txt.length > 1800) continue;
                            seenLinks.add(rawHref);
                            out.push({ permalink: rawHref, text: txt });
                            if (out.length >= 8) break;
                        }
                        return out;
                    }''')

                    for item in posts:
                        if patrol_sent >= max_comments or today_count + patrol_sent >= daily_limit:
                            break
                        plink = item["permalink"]
                        p_hash = hashlib.md5(plink.encode("utf-8")).hexdigest()[:16]
                        if p_hash in commented or p_hash in skipped_set:
                            continue

                        reply = ai_engine.generate_fb_group_patrol_comment(item["text"], products, config)
                        if not reply:
                            skipped_set.add(p_hash)
                            continue

                        await page.goto(plink, wait_until="domcontentloaded", timeout=25000)
                        await asyncio.sleep(3)
                        if "login" in page.url:
                            break

                        if await _submit_fb_comment(page, reply):
                            patrol_sent += 1
                            commented[p_hash] = {
                                "permalink": plink,
                                "post_snippet": item["text"][:100],
                                "reply_text": reply,
                                "at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            }
                            print(f"🎯 [FB 社團海巡搭話] {item['text'][:30]}... ➔ {reply}")
                            await asyncio.sleep(random.uniform(4.0, 7.0))
                except Exception as ge:
                    print(f"⚠️ [FB 社團海巡] 掃描 {g_url} 異常: {ge}")
        finally:
            await browser.close()

    state["daily_counts"][today] = today_count + patrol_sent
    state["skipped_hashes"] = list(skipped_set)[-400:]
    _save_state(acc_id, "fb_patrol_history.json", state)
    return patrol_sent


async def _ensure_next_group_joined_with_cooldown(
    acc_id: str,
    session_file: str,
    target_groups: list,
    cooldown_hours: float = 3.0,
) -> list:
    """
    安全分段申請加入尚未加入的目標 FB 社團：
    每次巡航最多點擊申請 1 個社團，且相鄰兩次申請強制間隔 cooldown_hours 小時，避免帳號同時連加遭風控。
    回傳目前已確認加入的社團清單。
    """
    state = _load_state(acc_id, "fb_join_history.json", {"joined": [], "pending_or_manual": [], "last_join_ts": 0})
    joined = list(state.get("joined") or [])
    pending = list(state.get("pending_or_manual") or [])
    last_ts = float(state.get("last_join_ts") or 0)

    next_target = None
    for g in (target_groups or []):
        if g not in joined and g not in pending:
            next_target = g
            break

    if not next_target:
        return joined

    if time.time() - last_ts < cooldown_hours * 3600:
        return joined

    resolved_session = account_manager.materialize_session_file(
        session_file, "FACEBOOK_SESSION_DATA", "facebook_session.json"
    )
    if not resolved_session or not os.path.exists(resolved_session):
        return joined

    async_pw, _use_pr = facebook_playwright.get_fb_async_playwright()
    async with async_pw() as p:
        browser, _context, page = await _launch_fb_context(p, resolved_session)
        try:
            await page.goto(next_target, wait_until="domcontentloaded", timeout=28000)
            await asyncio.sleep(3.5)
            if "login" in page.url:
                return joined

            join_btn = page.locator(
                "div[role='button']:has-text('Gabung ke grup'), "
                "div[role='button']:has-text('加入社團'), "
                "div[role='button']:has-text('Join group')"
            ).first
            joined_btn = page.locator(
                "div[role='button']:has-text('Bergabung'), "
                "div[role='button']:has-text('已加入'), "
                "div[role='button']:has-text('Joined')"
            ).first

            if await joined_btn.count() > 0 and await join_btn.count() == 0:
                if next_target not in joined:
                    joined.append(next_target)
            elif await join_btn.count() > 0:
                await join_btn.click()
                await asyncio.sleep(4)
                state["last_join_ts"] = time.time()
                if await joined_btn.count() > 0 and await join_btn.count() == 0:
                    joined.append(next_target)
                    print(f"✅ [FB 社團分批入群] 已成功加入社團: {next_target}")
                else:
                    pending.append(next_target)
                    print(f"ℹ️ [FB 社團分批入群] 已送出或待審核入群申請: {next_target}")
        except Exception as e:
            print(f"⚠️ [FB 社團分批入群] 檢查 {next_target} 異常: {e}")
        finally:
            await browser.close()

    state["joined"] = joined
    state["pending_or_manual"] = pending
    _save_state(acc_id, "fb_join_history.json", state)
    return joined


async def reply_fb_personal_dms_playwright(acc_id: str, session_file: str, products: list, config: dict, max_replies: int = 3) -> int:
    """
    透過 Patchright / Playwright 巡檢個人 Facebook Messenger 私訊與陌生訊息要求：
    跳過數週前舊訊息與自己最後發出的對話，對新進買家私訊以 AI 客服回覆並記錄歷史避免重複回覆。
    """
    resolved_session = account_manager.materialize_session_file(
        session_file, "FACEBOOK_SESSION_DATA", "facebook_session.json"
    )
    if not resolved_session or not os.path.exists(resolved_session):
        return 0

    dm_state = _load_state(acc_id, "fb_personal_dm_history.json", {"replied_hashes": [], "threads": {}})
    replied_hashes = set(dm_state.get("replied_hashes", []))
    sent_count = 0

    async_pw, _use_pr = facebook_playwright.get_fb_async_playwright()
    async with async_pw() as p:
        browser, _context, page = await _launch_fb_context(p, resolved_session)
        try:
            for inbox_url in ["https://www.facebook.com/messages/t/", "https://www.facebook.com/messages/requests/"]:
                if sent_count >= max_replies:
                    break
                try:
                    await page.goto(inbox_url, wait_until="domcontentloaded", timeout=28000)
                    await asyncio.sleep(3.5)
                    if "login" in page.url or "checkpoint" in page.url:
                        print("⚠️ [FB 個人私訊] Session 已失效或需驗證，跳過私訊巡檢。")
                        break

                    close_modal = page.locator("div[role='dialog'] [aria-label='關閉'], div[role='dialog'] [aria-label='Close'], div[role='dialog'] [aria-label='Tutup']").first
                    if await close_modal.count() > 0:
                        await close_modal.click()
                        await asyncio.sleep(0.8)

                    threads = await page.evaluate(r'''() => {
                        const links = Array.from(document.querySelectorAll('a[href*="/messages/t/"], a[href*="/messages/e2ee/t/"]'));
                        const out = [];
                        const seen = new Set();
                        for (const a of links) {
                            const href = (a.href || '').split('?')[0];
                            if (!href || seen.has(href)) continue;
                            const txt = (a.innerText || '').replace(/\s+/g, ' ').trim();
                            if (!txt) continue;
                            if (/\d+\s*(minggu|bulan|tahun|週|個月|年|week|month|year)/i.test(txt)) continue;
                            seen.add(href);
                            out.push({ href, snippet: txt });
                            if (out.length >= 5) break;
                        }
                        return out;
                    }''')

                    for th in threads:
                        if sent_count >= max_replies:
                            break
                        await page.goto(th["href"], wait_until="domcontentloaded", timeout=25000)
                        await asyncio.sleep(2.5)
                        if "login" in page.url or "checkpoint" in page.url:
                            break

                        body_pin = await page.evaluate("() => /PIN untuk mengakses|Enter PIN|輸入 PIN/i.test((document.body.innerText||'').slice(0,800))")
                        if body_pin:
                            continue

                        last_msg = await page.evaluate(r'''() => {
                            const main = document.querySelector('div[role="main"]');
                            if (!main) return '';
                            const rows = Array.from(main.querySelectorAll('div[role="row"], div[dir="auto"]'));
                            const texts = rows.map(r => (r.innerText || '').trim()).filter(t => t && t.length >= 2 && t.length < 300);
                            return texts.length ? texts[texts.length - 1] : '';
                        }''')
                        if not last_msg or any(last_msg.startswith(pfx) for pfx in ("你已傳送", "You sent", "Anda mengirim", "Anda:")):
                            continue

                        past = dm_state.get("threads", {}).get(th["href"], [])
                        if past and past[-1].get("text") == last_msg:
                            continue

                        m_hash = hashlib.md5(f"{th['href']}::{last_msg}".encode("utf-8")).hexdigest()[:16]
                        if m_hash in replied_hashes:
                            continue

                        reply = ai_engine.generate_sales_support_reply("Facebook 個人私訊", last_msg, products, config, conversation_history=past)
                        if not reply:
                            continue

                        box = page.locator("div[role='main'] div[role='textbox']").first
                        if await box.count() > 0:
                            await box.click()
                            await page.keyboard.type(reply, delay=20)
                            await page.keyboard.press("Enter")
                            await asyncio.sleep(2.5)
                            sent_count += 1
                            replied_hashes.add(m_hash)
                            past.append({"role": "buyer", "text": last_msg})
                            past.append({"role": "seller", "text": reply})
                            dm_state.setdefault("threads", {})[th["href"]] = past[-10:]
                            try:
                                import hq_inbox
                                hq_inbox.notify_owner_handoff("Facebook 個人私訊", f"FB 買家 {th['href'].split('/')[-1][:10]}", last_msg, reply)
                            except Exception:
                                pass
                            print(f"📩 [FB 個人私訊回覆] {last_msg[:25]} ➔ {reply}")
                except Exception as ie:
                    print(f"⚠️ [FB 個人私訊] 檢查 {inbox_url} 異常: {ie}")
        finally:
            await browser.close()

    dm_state["replied_hashes"] = list(replied_hashes)[-400:]
    _save_state(acc_id, "fb_personal_dm_history.json", dm_state)
    return sent_count


async def run_fb_commerce_cycle(acc_id: str) -> dict:
    """
    Facebook 商業完整營運週期：
    1. 安全分批申請加入尚未加入之目標社團（每次最多 1 個、間隔 >= 3 小時）
    2. 檢查上週熱門時段每日 4 個隨機發文排程，優先針對已加入社團發布 AI 差異化文案
    3. 執行 FB 粉專 API 留言/私訊回覆 ＋ 社團自家貼文留言回覆 ＋ 社團海巡搭話 ＋ 個人 Messenger 私訊回覆
    """
    acc = account_manager.get_account(acc_id)
    if not acc:
        return {"success": False, "error": f"找不到帳號 {acc_id}"}

    products = ig_manager.load_products()
    avail_products = [p for p in products if str(p.get("status", "AVAILABLE")).upper() == "AVAILABLE"]
    cfg = account_manager.get_global_settings()
    session_file = os.path.join(BASE_DIR, "accounts", acc_id, "facebook_session.json")

    # 彙總所有目標社團清單 (優先讀取帳號設定，其次讀取商品內建 target_fb_groups)
    target_groups = list(acc.get("target_fb_groups") or [])
    if not target_groups:
        for p in avail_products:
            for g in (p.get("target_fb_groups") or []):
                if g not in target_groups:
                    target_groups.append(g)

    joined_groups = await _ensure_next_group_joined_with_cooldown(
        acc_id, session_file, target_groups, cooldown_hours=float(acc.get("fb_join_cooldown_hours") or 3.0)
    )
    post_pool = joined_groups if joined_groups else target_groups

    posted_group_res = None
    fb_daily_target = int(acc.get("fb_daily_post_count") or len(post_pool) or 3)
    due_slot = fb_analytics.get_due_slot(acc_id, post_pool, daily_count=fb_daily_target) if post_pool else None

    if due_slot and avail_products:
        slot_idx = due_slot["slot_index"]
        raw_g = due_slot.get("group_url") or (post_pool[slot_idx % len(post_pool)])
        target_group = raw_g if (not joined_groups or raw_g in joined_groups) else joined_groups[slot_idx % len(joined_groups)]
        # 輪替選擇商品（依 slot_index 輪流展示）
        prod = avail_products[slot_idx % len(avail_products)]

        # 收集今日已用過的文案變體，確保每次都不一樣
        prev_metrics = fb_analytics.load_fb_metrics(acc_id)
        recent_variants = [m.get("variant_text", "") for m in prev_metrics[-4:]]
        post_text = ai_engine.rewrite_fb_group_post(prod, target_group, slot_idx, recent_variants, cfg)

        # 解析本地商品圖片（若為 products/media/... 直接取本地路徑上傳）
        img_val = prod.get("image_url", "")
        local_img = os.path.join(BASE_DIR, img_val) if img_val and not img_val.startswith("http") else None
        if local_img and not os.path.exists(local_img):
            local_img = None

        try:
            posted_group_res = await facebook_playwright.post_to_facebook_group(
                target_group, post_text, media_path=local_img, session_file=session_file
            )
            if posted_group_res.get("success"):
                fb_analytics.mark_slot_completed(acc_id, slot_idx, "DONE")
                fb_analytics.record_fb_post_metric(acc_id, {
                    "product_id": prod.get("id"),
                    "group_url": target_group,
                    "permalink": posted_group_res.get("permalink", ""),
                    "variant_text": post_text,
                    "slot_index": slot_idx
                })
            elif posted_group_res.get("needs_participant_approval"):
                jstate = _load_state(acc_id, "fb_join_history.json", {"joined": [], "pending_or_manual": [], "last_join_ts": 0})
                jstate["joined"] = [g for g in jstate.get("joined", []) if g != target_group]
                if target_group not in jstate.setdefault("pending_or_manual", []):
                    jstate["pending_or_manual"].append(target_group)
                _save_state(acc_id, "fb_join_history.json", jstate)
        except Exception as fe:
            print(f"⚠️ [FB 社團排程發文] 執行失敗: {fe}")

    # 2. 自動回覆粉專留言/私訊（Graph API）、自家社團貼文留言、海巡別人貼文、以及個人 Messenger 私訊
    page_res = reply_fb_page_comments_and_dms(acc_id, acc, products, cfg)
    group_cmt_count = await reply_fb_group_comments_playwright(acc_id, session_file, products, cfg)
    patrol_count = 0
    if acc.get("fb_patrol_enabled", True) and target_groups:
        patrol_count = await patrol_fb_groups_playwright(
            acc_id,
            session_file,
            target_groups,
            avail_products,
            cfg,
            max_comments=int(acc.get("fb_patrol_single_limit") or 2),
            daily_limit=int(acc.get("fb_patrol_daily_limit") or 6),
        )
    personal_dm_count = await reply_fb_personal_dms_playwright(acc_id, session_file, products, cfg)

    return {
        "success": True,
        "group_posted": bool(posted_group_res and posted_group_res.get("success")),
        "page_api_res": page_res,
        "group_comments_replied": group_cmt_count,
        "group_patrol_commented": patrol_count,
        "personal_dms_replied": personal_dm_count,
    }
