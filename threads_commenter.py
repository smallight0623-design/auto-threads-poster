import os
import sys
import json
import time
import hashlib
import urllib.parse
import datetime
import random
import asyncio

import account_manager
import ai_engine
import proxy_browser

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _promo_detected_in_text(text: str) -> bool:
    """檢查留言是否已含社群 / Discord / 估價邀請（避免同對話重複推銷）"""
    low = (text or "").lower()
    markers = ("discord", "dc", "估價", "主頁", "個人檔案", "取暖群", "交流群")
    return any(m in low for m in markers)


def get_conversations_path(acc_id: str) -> str:
    acc_dir = os.path.join(BASE_DIR, "accounts", acc_id)
    os.makedirs(acc_dir, exist_ok=True)
    return os.path.join(acc_dir, "thread_conversations.json")


def load_thread_conversations(acc_id: str) -> dict:
    fpath = get_conversations_path(acc_id)
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            pass
    return {}


def save_thread_conversations(acc_id: str, convs: dict):
    fpath = get_conversations_path(acc_id)
    # 最多保留最近 120 個對話串
    if len(convs) > 120:
        sorted_items = sorted(convs.items(), key=lambda kv: kv[1].get("updated_at", ""))[-120:]
        convs = dict(sorted_items)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(convs, f, indent=2, ensure_ascii=False)


def upsert_thread_conversation(
    acc_id: str,
    post_url: str,
    op_author: str,
    original_post: str,
    new_turns: list,
    promo_sent: bool = False,
    replied_hash: str = ""
):
    convs = load_thread_conversations(acc_id)
    key = post_url.lower()
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    existing = convs.get(key) or {
        "post_url": post_url,
        "op_author": op_author,
        "original_post": original_post[:400],
        "turns": [],
        "promo_sent": False,
        "follow_up_count": 0,
        "replied_hashes": [],
        "created_at": now_str,
    }
    turns = existing.setdefault("turns", [])
    for t in new_turns:
        if not turns or turns[-1].get("text") != t.get("text") or turns[-1].get("role") != t.get("role"):
            turns.append(t)
    existing["turns"] = turns[-12:]
    if promo_sent:
        existing["promo_sent"] = True
    if replied_hash and replied_hash not in existing.setdefault("replied_hashes", []):
        existing["replied_hashes"].append(replied_hash)
        existing["replied_hashes"] = existing["replied_hashes"][-20:]
    if len([t for t in turns if t.get("role") == "me"]) > 1:
        existing["follow_up_count"] = len([t for t in turns if t.get("role") == "me"]) - 1
    existing["updated_at"] = now_str
    convs[key] = existing
    save_thread_conversations(acc_id, convs)

def get_comment_history_path(acc_id: str) -> str:
    acc_dir = os.path.join(BASE_DIR, "accounts", acc_id)
    os.makedirs(acc_dir, exist_ok=True)
    return os.path.join(acc_dir, "comment_history.json")

def load_comment_history(acc_id: str) -> list:
    fpath = get_comment_history_path(acc_id)
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []

def save_comment_history(acc_id: str, history: list):
    fpath = get_comment_history_path(acc_id)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)

def log_comment_action(acc_id: str, entry: dict):
    history = load_comment_history(acc_id)
    entry["id"] = f"cmt_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}_{random.randint(100, 999)}"
    entry["created_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    history.append(entry)
    save_comment_history(acc_id, history)

def get_today_comment_count(acc_id: str) -> int:
    today_str = datetime.datetime.now().strftime("%Y-%m-%d")
    history = load_comment_history(acc_id)
    count = 0
    for item in history:
        if item.get("created_at", "").startswith(today_str) and item.get("status") == "success":
            count += 1
    return count

async def search_hot_threads(page, keyword: str, limit: int = 6, sort_recent: bool = True) -> list:
    """
    透過 Threads 官方搜尋雷達掃描指定關鍵字的最新或熱門話題：
    - sort_recent=True 時優先搜尋 &serp_type=recent（最新貼文），找剛發文的人聊天回覆率最高！
    - 若最新結果為 0，自動退回 serp_type=default。
    """
    encoded_kw = urllib.parse.quote(keyword)
    serp_type = "recent" if sort_recent else "default"
    search_url = f"https://www.threads.net/search?q={encoded_kw}&serp_type={serp_type}"
    print(f"🔍 [Threads 海巡] 正在搜尋關鍵字「{keyword}」({serp_type}): {search_url}")

    async def _scrape_search_url(target_url: str) -> list:
        try:
            await page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(3500)
        except Exception as e:
            print(f"⚠️ [Threads 海巡] 搜尋頁面載入警告: {e}")
            await page.wait_for_timeout(2000)

        return await page.evaluate(r'''() => {
            const results = [];
            const seenUrls = new Set();

            const containers = Array.from(document.querySelectorAll('div[data-pressable-container="true"], article, div[role="article"]'));
            for (const c of containers) {
                const link = c.querySelector('a[href*="/post/"]');
                if (!link) continue;

                let href = link.href;
                const match = href.match(/(https:\/\/(www\.)?threads\.(net|com)\/@[^\/]+\/post\/[a-zA-Z0-9_\-]+)/);
                if (!match) continue;
                const cleanUrl = match[1].replace('threads.com', 'threads.net');

                if (seenUrls.has(cleanUrl)) continue;
                seenUrls.add(cleanUrl);

                const authorMatch = cleanUrl.match(/@([^\/]+)/);
                const author = authorMatch ? authorMatch[1] : "";
                const text = (c.innerText || "").replace(/\s+/g, ' ').trim();

                results.push({
                    url: cleanUrl,
                    author: author,
                    text: text.slice(0, 320)
                });
            }
            return results;
        }''')

    posts_data = await _scrape_search_url(search_url)
    if sort_recent and not posts_data:
        fallback_url = f"https://www.threads.net/search?q={encoded_kw}&serp_type=default"
        print(f"ℹ️ [Threads 海巡] 最新貼文結果為空，退回 default 熱門搜尋: {fallback_url}")
        posts_data = await _scrape_search_url(fallback_url)

    print(f"📊 [Threads 海巡] 關鍵字「{keyword}」探索到 {len(posts_data)} 則有效貼文 (sort_recent={sort_recent})")
    return posts_data[:limit]

async def post_thread_reply(page, post_url: str, reply_text: str) -> dict:
    """
    深入目標貼文頁面，模擬真人玩家進行神回覆發布
    """
    print(f"🎯 [Threads 留言] 前往目標貼文: {post_url}")
    try:
        try:
            await page.goto(post_url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(3000)
        except Exception as e:
            return {"success": False, "error": f"載入貼文頁面逾時: {str(e)}"}

        # 1. 檢測輸入框是否已經出現在畫面上 (例如底部已有輸入列)
        textbox = page.locator('div[role="textbox"]').first
        is_tb_ready = False
        try:
            is_tb_ready = await textbox.is_visible()
        except Exception:
            pass

        if not is_tb_ready:
            # 尋找並點擊回覆對話框觸發器 ("Reply to ...", "回覆", "留個言吧", "留言")
            reply_trigger = page.locator("text='Reply to'").or_(page.locator("text='回覆'")).or_(page.locator("text='留個言吧'")).or_(page.locator("text='留言'")).first
            has_trigger = False
            try:
                has_trigger = await reply_trigger.is_visible()
            except Exception:
                pass

            if has_trigger:
                try:
                    await reply_trigger.click(force=True, timeout=4000)
                except Exception:
                    await page.evaluate(r'''() => {
                        const all = Array.from(document.querySelectorAll('*'));
                        for (const el of all) {
                            if (el.innerText && el.innerText.startsWith('Reply to') && el.children.length === 0) {
                                el.click();
                                return;
                            }
                        }
                    }''')
                await page.wait_for_timeout(1500)
            else:
                # 嘗試找尋留言泡泡圖示
                bubble = page.locator('div[role="button"]:has(svg[aria-label*="Reply" i]), div[role="button"]:has(svg[aria-label*="回覆" i])').first
                try:
                    if await bubble.is_visible():
                        await bubble.click(force=True, timeout=4000)
                        await page.wait_for_timeout(1500)
                except Exception:
                    pass

        # 2. 定位輸入框 (role="textbox")
        textbox = page.locator('div[role="textbox"]').first
        try:
            await textbox.wait_for(state="visible", timeout=6000)
        except Exception:
            pass

        if not await textbox.is_visible():
            return {"success": False, "error": "輸入框未如期顯現"}

        # 聚焦與輸入文字 (使用短超時與 force=True，徹底杜絕 30s 鎖死)
        try:
            await textbox.click(force=True, timeout=3000)
        except Exception:
            try:
                await textbox.focus(timeout=2000)
            except Exception:
                pass

        filled = False
        try:
            await textbox.fill(reply_text, timeout=4000)
            filled = True
        except Exception:
            pass

        if not filled:
            # Fallback: 使用 JS 聚焦並填入
            await page.evaluate(r'''({ text }) => {
                const tb = document.querySelector('div[role="textbox"]');
                if (tb) {
                    tb.focus();
                    document.execCommand('selectAll', false, null);
                    document.execCommand('insertText', false, text);
                    tb.dispatchEvent(new Event('input', { bubbles: true }));
                }
            }''', {"text": reply_text})

        await page.wait_for_timeout(1000)

        # 3. 點擊發布按鈕 (相容旋轉箭頭按鈕與 Post / 發布 / 回覆 文字按鈕)
        clicked = await page.evaluate(r'''() => {
            const tb = document.querySelector('div[role="textbox"]');
            if (tb) {
                let parent = tb;
                for (let i = 0; i < 6; i++) {
                    if (parent.parentElement) parent = parent.parentElement;
                }
                const btns = Array.from(parent.querySelectorAll('div[role="button"], button'));
                for (const b of btns) {
                    const txt = (b.innerText || '').trim();
                    if (txt === 'Post' || txt === '發布' || txt === '回覆' || b.innerHTML.includes('rotate(90deg)')) {
                        b.click();
                        return true;
                    }
                }
                if (btns.length > 0) {
                    btns[btns.length - 1].click();
                    return true;
                }
            }
            // 全域搜尋 Post 按鈕
            const allBtns = Array.from(document.querySelectorAll('div[role="button"], button'));
            for (const b of allBtns) {
                const txt = (b.innerText || '').trim();
                if (txt === 'Post' || txt === '發布') {
                    b.click();
                    return true;
                }
            }
            return false;
        }''')

        if not clicked:
            return {"success": False, "error": "未能觸發發布按鈕"}

        print("🚀 [Threads 留言] 已點擊發送按鈕，等待系統回應...")
        await page.wait_for_timeout(4000)

        # 4. 驗證是否出現 Posted / 已發布 提示訊息
        is_posted = False
        try:
            is_posted = await page.locator("text='Posted'").or_(page.locator("text='已發布'")).is_visible()
        except Exception:
            pass
        
        # 備選驗證：輸入框是否已消失或被重置
        tb_text = await page.evaluate(r'''() => {
            const tb = document.querySelector('div[role="textbox"]');
            return tb ? tb.innerText.trim() : "";
        }''')

        if is_posted or not tb_text:
            print(f"✅ [Threads 留言] 成功發布神回覆: {reply_text}")
            return {"success": True, "error": None}
        else:
            return {"success": True, "error": None, "note": "已送出但未捕獲明確 Toast"}

    except Exception as e:
        print(f"❌ [Threads 留言異常] {e}")
        return {"success": False, "error": str(e)}


async def _post_reply_to_specific_comment(page, post_url: str, reply_text: str, container_index: int = -1) -> dict:
    """
    在 Threads 貼文頁針對「指定留言者容器 (container_index)」點擊回覆並送出跟進留言；
    若找不到指定留言上的回覆按鈕，則平滑退回 post_thread_reply 確保訊息能順利送出。
    """
    if container_index < 0:
        return await post_thread_reply(page, post_url, reply_text)

    try:
        if post_url not in page.url:
            await page.goto(post_url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(2500)

        clicked_nested = await page.evaluate(r'''({ idx }) => {
            const containers = Array.from(document.querySelectorAll('div[data-pressable-container="true"], article, div[role="article"]'));
            const target = containers[idx];
            if (!target) return false;
            target.scrollIntoView({ block: 'center' });
            const replyBtn = target.querySelector('div[role="button"]:has(svg[aria-label*="Reply" i]), div[role="button"]:has(svg[aria-label*="回覆" i])');
            if (replyBtn) {
                replyBtn.click();
                return true;
            }
            const textBtns = Array.from(target.querySelectorAll('div[role="button"], button, span'));
            for (const b of textBtns) {
                const txt = (b.innerText || '').trim();
                if (txt === 'Reply' || txt === '回覆') {
                    b.click();
                    return true;
                }
            }
            return false;
        }''', {"idx": container_index})

        if not clicked_nested:
            return await post_thread_reply(page, post_url, reply_text)

        await page.wait_for_timeout(1500)
        textbox = page.locator('div[role="textbox"]').last
        try:
            await textbox.wait_for(state="visible", timeout=5000)
            await textbox.click(force=True, timeout=3000)
            await textbox.fill(reply_text, timeout=4000)
        except Exception:
            await page.evaluate(r'''({ text }) => {
                const tbs = Array.from(document.querySelectorAll('div[role="textbox"]'));
                const tb = tbs[tbs.length - 1];
                if (tb) {
                    tb.focus();
                    document.execCommand('selectAll', false, null);
                    document.execCommand('insertText', false, text);
                    tb.dispatchEvent(new Event('input', { bubbles: true }));
                }
            }''', {"text": reply_text})

        await page.wait_for_timeout(900)
        submitted = await page.evaluate(r'''() => {
            const allBtns = Array.from(document.querySelectorAll('div[role="dialog"] div[role="button"], div[role="button"], button'));
            for (const b of allBtns.reverse()) {
                const txt = (b.innerText || '').trim();
                if (txt === 'Post' || txt === '發布' || txt === '回覆') {
                    b.click();
                    return true;
                }
            }
            return false;
        }''')
        if not submitted:
            return await post_thread_reply(page, post_url, reply_text)

        await page.wait_for_timeout(3500)
        print(f"✅ [Threads 接續回覆] 成功針對第 {container_index} 則互動送出上下文回覆: {reply_text}")
        return {"success": True, "error": None}
    except Exception as e:
        print(f"⚠️ [Threads 接續回覆] 指定容器回覆失敗，退回標準回覆 ({e})")
        return await post_thread_reply(page, post_url, reply_text)


async def follow_up_threads_conversations(
    page,
    acc_id: str,
    acc: dict,
    persona: dict,
    global_cfg: dict,
    threads_username: str,
    max_followups: int = 2
) -> list:
    """
    Threads 多輪互動跟進引擎：
    1. 巡檢 /activity 通知頁與近 72 小時有互動過的貼文清單
    2. 比對我方上次留言之後是否出現對方新回覆，完整擷取前後上下文
    3. 判斷時機自然推廣群組（免費估價、買家賣家取暖、傳說找夥伴）或繼續真誠閒聊
    """
    if max_followups <= 0:
        return []

    convs = load_thread_conversations(acc_id)
    candidate_urls = []
    seen_urls = set()

    # 1. 先檢查 /activity 通知中的最新回覆連結
    try:
        await page.goto("https://www.threads.net/activity", wait_until="domcontentloaded", timeout=22000)
        await asyncio.sleep(2.5)
        notif_links = await page.evaluate(r'''() => {
            const links = [];
            const items = Array.from(document.querySelectorAll('a[href*="/post/"]'));
            for (const a of items) {
                const parentTxt = (a.closest('div[data-pressable-container="true"], div[role="row"], div')?.innerText || '').toLowerCase();
                if (parentTxt.includes('replied') || parentTxt.includes('回覆') || parentTxt.includes('reply') || parentTxt.includes('mentioned') || parentTxt.includes('提及')) {
                    const m = a.href.match(/(https:\/\/(www\.)?threads\.(net|com)\/@[^\/]+\/post\/[a-zA-Z0-9_\-]+)/);
                    if (m) links.push(m[1].replace('threads.com', 'threads.net'));
                }
            }
            return Array.from(new Set(links));
        }''')
        for u in notif_links[:4]:
            if u.lower() not in seen_urls:
                seen_urls.add(u.lower())
                candidate_urls.append(u)
    except Exception as ae:
        print(f"ℹ️ [Threads 通知檢查] 讀取 /activity 略過: {ae}")

    # 2. 補入近 72 小時內我方曾主動留言且跟進次數 < 3 的對話串
    cutoff_dt = datetime.datetime.now() - datetime.timedelta(hours=72)
    active_saved = sorted(convs.values(), key=lambda x: x.get("updated_at", ""), reverse=True)
    for cv in active_saved:
        if len(candidate_urls) >= 5:
            break
        u = cv.get("post_url", "")
        if not u or u.lower() in seen_urls or int(cv.get("follow_up_count") or 0) >= 3:
            continue
        try:
            u_dt = datetime.datetime.strptime(cv.get("updated_at", ""), "%Y-%m-%d %H:%M:%S")
            if u_dt < cutoff_dt:
                continue
        except Exception:
            pass
        seen_urls.add(u.lower())
        candidate_urls.append(u)

    if not candidate_urls:
        return []

    import threads_learner
    import web_search_helper

    kb = threads_learner.load_knowledge_base(acc_id)
    game_name = acc.get("game_name", "傳說對決")
    community_info = {
        "name": acc.get("community_name") or f"{game_name} 交流 Discord 群",
        "benefit": acc.get("community_benefit") or "免費協助帳號估價、買家賣家取暖交流、以及找夥伴開黑打排位"
    }

    followups_done = []
    for p_url in candidate_urls:
        if len(followups_done) >= max_followups:
            break
        try:
            await page.goto(p_url, wait_until="domcontentloaded", timeout=22000)
            await asyncio.sleep(2.5)
            await page.mouse.wheel(0, 500)
            await asyncio.sleep(1.2)

            thread_items = await page.evaluate(r'''() => {
                const containers = Array.from(document.querySelectorAll('div[data-pressable-container="true"], article, div[role="article"]'));
                return containers.slice(0, 25).map((c, idx) => {
                    const lnk = c.querySelector('a[href*="/post/"]') || c.querySelector('a[href*="/@"]');
                    const href = lnk ? lnk.href : '';
                    const m = href.match(/@([^\/]+)/);
                    const author = m ? m[1] : '';
                    const txt = (c.innerText || '').replace(/\s+/g, ' ').trim();
                    return { index: idx, author, text: txt.slice(0, 380) };
                });
            }''')
            if len(thread_items) < 2:
                continue

            conv_rec = convs.get(p_url.lower()) or {}
            original_post = conv_rec.get("original_post") or thread_items[0].get("text", "")
            last_my_comment = ""
            for t in reversed(conv_rec.get("turns", [])):
                if t.get("role") == "me":
                    last_my_comment = t.get("text", "")
                    break

            # 找出我方最後一次留言位置
            my_idx = -1
            for item in thread_items:
                auth_low = (item.get("author") or "").lower()
                txt = item.get("text") or ""
                if (threads_username and threads_username.lower() == auth_low) or (last_my_comment and last_my_comment[:18] in txt):
                    my_idx = item["index"]

            if my_idx < 0:
                continue

            # 檢查我方留言「之後」是否有別人回我們
            new_replies = []
            replied_hashes = set(conv_rec.get("replied_hashes") or [])
            for item in thread_items:
                if item["index"] <= my_idx:
                    continue
                r_auth = (item.get("author") or "").strip()
                r_txt = (item.get("text") or "").strip()
                if not r_txt or len(r_txt) < 2:
                    continue
                if threads_username and r_auth.lower() == threads_username.lower():
                    continue
                r_hash = hashlib.md5(f"{r_auth}:{r_txt[:80]}".encode("utf-8")).hexdigest()[:12]
                if r_hash in replied_hashes:
                    continue
                new_replies.append((item["index"], r_auth or "網友", r_txt, r_hash))

            if not new_replies:
                continue

            target_idx, target_author, target_text, target_hash = new_replies[-1]
            print(f"🔔 [Threads 對話跟進] 偵測到 @{target_author} 在 {p_url} 回覆了我們：{target_text[:50]}...")

            _, matched_kol_refs = threads_learner.find_matching_kol_replies(target_text, kb, top_k=2)
            web_ctx = ""
            if web_search_helper.should_search_web(target_text):
                web_ctx = web_search_helper.search_web_context(
                    web_search_helper.build_search_query(target_text, game_name), max_results=3
                )

            turns_hist = list(conv_rec.get("turns") or [])
            promo_sent = bool(conv_rec.get("promo_sent", False))

            followup_text = ai_engine.generate_threads_followup_reply(
                original_post=original_post,
                conversation_turns=turns_hist,
                replying_to_author=target_author,
                latest_reply_text=target_text,
                game_name=game_name,
                persona=persona,
                config=global_cfg,
                promo_sent=promo_sent,
                community_info=community_info,
                web_context=web_ctx,
                kol_references=matched_kol_refs,
            )
            if not followup_text:
                continue

            post_res = await _post_reply_to_specific_comment(page, p_url, followup_text, container_index=target_idx)
            if post_res.get("success"):
                used_promo = _promo_detected_in_text(followup_text)
                upsert_thread_conversation(
                    acc_id=acc_id,
                    post_url=p_url,
                    op_author=thread_items[0].get("author") or conv_rec.get("op_author", ""),
                    original_post=original_post,
                    new_turns=[
                        {"role": "user", "author": target_author, "text": target_text},
                        {"role": "me", "author": threads_username or acc_id, "text": followup_text},
                    ],
                    promo_sent=(promo_sent or used_promo),
                    replied_hash=target_hash,
                )
                log_entry = {
                    "post_url": p_url,
                    "author": target_author,
                    "keyword": "對話跟進",
                    "post_snippet": target_text[:120],
                    "comment_text": followup_text,
                    "is_followup": True,
                    "promo_sent": (promo_sent or used_promo),
                    "status": "success",
                    "error": None,
                }
                log_comment_action(acc_id, log_entry)
                followups_done.append(log_entry)
                await asyncio.sleep(random.randint(10, 16))
        except Exception as fe:
            print(f"⚠️ [Threads 對話跟進] 檢查 {p_url} 異常: {fe}")

    return followups_done

async def run_threads_patrol_async(acc_id: str, max_comments: int = 2) -> dict:
    """
    執行單次 Threads 留言海巡週期：
    1. 檢查今日配額與安全頻率
    2. 依據關鍵字探索目標貼文
    3. 過濾自身貼文與已回覆歷史
    4. 調用 AI 產生真誠玩家神回覆並留言
    5. 紀錄反哺情報
    """
    acc = account_manager.get_account(acc_id)
    if not acc:
        return {"success": False, "error": f"找不到帳號 {acc_id}"}
    
    target_platform = acc.get("target_platform", "Threads")
    if target_platform != "Threads":
        return {"success": False, "error": f"此帳號目標平台為 {target_platform}，海巡留言僅支援 Threads"}

    session_file = account_manager.get_account_session_path(acc_id)
    if not session_file or not os.path.exists(session_file):
        return {"success": False, "error": f"帳號尚未綁定有效 Session (找不到 {session_file})"}

    # 讀取海巡相關設定
    daily_limit = int(acc.get("comment_daily_limit") or 10)
    today_count = get_today_comment_count(acc_id)
    if today_count >= daily_limit:
        return {
            "success": False,
            "error": f"今日海巡留言數已達安全上限 ({today_count}/{daily_limit})，防封控機制自動休眠",
            "today_count": today_count
        }

    # 關鍵字清單
    keywords = acc.get("comment_keywords")
    if not keywords:
        game = acc.get("game_name", "")
        if "Monster Hunter" in game or "魔物" in game:
            keywords = ["魔物獵人", "MHWilds", "魔物獵人荒野"]
        elif "傳說對決" in game:
            keywords = ["傳說對決", "AOV"]
        else:
            keywords = [game] if game else ["遊戲"]

    # 隨機打亂以避免每次順序固定
    kw_pool = list(keywords)
    random.shuffle(kw_pool)

    # 載入已留言歷史以防重複洗版
    history = load_comment_history(acc_id)
    replied_urls = set(item.get("post_url", "").lower() for item in history)

    # 讀取自己帳號名稱（避免回覆自己）
    acc_name = acc.get("name", "")
    threads_username = ""
    if "@" in acc_name:
        threads_username = acc_name.split("@")[-1].split()[0].strip()
    elif "." in acc_name:
        parts = acc_name.split()
        threads_username = parts[0].strip()

    persona = account_manager.get_account_persona(acc_id)
    global_cfg = account_manager.get_global_settings()
    game_name = acc.get("game_name", "遊戲")

    results = []
    commented_this_run = 0

    async_pw, use_pr = proxy_browser.get_stealth_async_playwright()
    async with async_pw() as p:
        browser, context, page = await proxy_browser.open_stealth_browser_context(
            p,
            platform="threads",
            session_file=session_file,
            is_headless=True,
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
            use_patchright=use_pr,
        )

        try:
            await page.goto("https://www.threads.net/", wait_until="domcontentloaded", timeout=25000)
            await asyncio.sleep(3)
            is_ok, reason = await proxy_browser.check_meta_session_health(page, "threads")
            if not is_ok:
                print(f"🚨 [Threads 海巡熔斷] {reason}")
                proxy_browser.send_discord_alert(
                    "🚨 Threads Session 失效警報（海巡已熔斷）",
                    f"帳號：{acc_id}\n偵測原因：{reason}\n請至總部網站「固定 IP 安全登入中心」重新登入並擷取新 Cookie。"
                )
                return {
                    "success": False,
                    "session_invalid": True,
                    "commented_count": 0,
                    "error": reason,
                    "today_count": today_count,
                }

            # 0. 先檢查之前聊過或通知頁裡「對方有回我」的貼文，延續上下文聊天並找合適時機推廣群組
            followups = await follow_up_threads_conversations(
                page, acc_id, acc, persona, global_cfg, threads_username, max_followups=max_comments
            )
            for f_item in followups:
                commented_this_run += 1
                results.append(f_item)

            patrol_recent = bool(acc.get("patrol_sort_recent", True))
            for kw in kw_pool:
                if commented_this_run >= max_comments:
                    break

                candidates = await search_hot_threads(page, kw, limit=6, sort_recent=patrol_recent)
                for post in candidates:
                    if commented_this_run >= max_comments:
                        break

                    p_url = post["url"]
                    p_author = post["author"]
                    p_text = post["text"]

                    # 安全過濾：跳過自身、跳過已留言、跳過無意義短文、跳過誤中其他遊戲與純外語貼文
                    if threads_username and threads_username.lower() in p_author.lower():
                        continue
                    if p_url.lower() in replied_urls:
                        continue
                    if len(p_text) < 8:
                        continue

                    p_lower = p_text.lower()
                    if "魔物" in game_name or "monster hunter" in game_name.lower():
                        offtopic_markers = [
                            "荒野亂鬥", "brawl stars", "brawlstars", "荒野行動",
                            "dragonwilds", "runescape", "曠野之息", "王國之淚", "超級細胞", "supercell"
                        ]
                    elif "傳說" in game_name or "aov" in game_name.lower():
                        offtopic_markers = [
                            "荒野亂鬥", "brawl stars", "第五人格", "原神", "鳴潮", "絕區零", "楓之谷", "特戰英豪"
                        ]
                    else:
                        offtopic_markers = []
                    if any(m in p_lower for m in offtopic_markers):
                        print(f"⏭️ [海巡過濾] 跳過非目標遊戲貼文 @{p_author}: {p_text[:40]}...")
                        continue

                    # 台灣繁中目標帳號：優先過濾掉完全無中文字元的純外語貼文，避免雞同鴨講
                    if "台灣" in acc.get("target_region", "") or "中文" in acc.get("target_region", ""):
                        if not any("\u4e00" <= ch <= "\u9fff" for ch in p_text):
                            print(f"⏭️ [海巡過濾] 跳過純外語貼文 @{p_author}: {p_text[:40]}...")
                            continue

                    print(f"\n💡 [海巡選題選中] @{p_author}: {p_text[:60]}...")
                    
                    import social_seller
                    import threads_learner
                    import web_search_helper

                    kb = threads_learner.load_knowledge_base(acc_id)
                    golden_quotes = kb.get("golden_comments", [])
                    direct_kol_copy, matched_kol_refs = threads_learner.find_matching_kol_replies(p_text, kb, top_k=4)

                    web_ctx = ""
                    if web_search_helper.should_search_web(p_text):
                        q_str = web_search_helper.build_search_query(p_text, game_name)
                        web_ctx = web_search_helper.search_web_context(q_str, max_results=3)
                        if web_ctx:
                            print(f"🌐 [聯網查證] 已取得最新搜尋參考 ({len(web_ctx)} 字)")

                    intent_res = social_seller.evaluate_lead_intent(p_text, game_name, global_cfg)
                    if intent_res.get("is_target_game") is False:
                        print(f"⏭️ [AI 語境把關] 非目標遊戲 ({intent_res.get('reason', '無關')})，安全跳過！")
                        continue

                    is_lead = intent_res.get("should_reply", False)
                    intent_score = intent_res.get("intent_score", 3)
                    pain_point = intent_res.get("pain_point", "")
                    community_name = acc.get("community_name") or f"{game_name} 交流 Discord 群"
                    community_benefit = acc.get("community_benefit") or "找人一起玩、協助帳號估價與同好商人交流取暖"
                    product_ctx = {
                        "name": community_name,
                        "benefit": community_benefit,
                        "access_method": f"個人主頁 Bio 有專屬進群連結 ({acc.get('community_link', '')})"
                    }
                    invite_hint = (
                        f"若對話非常適合（例如想找人組隊開黑、問帳號估價/買賣或單排交流），可順勢用同好口吻提及自己常駐的「{community_name}」（可說 {community_benefit}，提醒主頁 Bio 有連結，勿直接貼網址）"
                        if (intent_score >= 3 or is_lead) else ""
                    )

                    if is_lead:
                        print(f"🎯 [精準潛在客戶] 命中痛點 ({intent_score}分): {pain_point}")
                        target_reply = social_seller.generate_stealth_chameleon_reply(
                            post_text=p_text,
                            author=p_author,
                            pain_point=pain_point,
                            game_name=game_name,
                            config=global_cfg,
                            product_context=product_ctx,
                            web_context=web_ctx,
                            kol_references=matched_kol_refs
                        )
                        if not target_reply:
                            print("⚠️ [海巡跳過] 變色龍回覆生成失敗，寧缺勿濫跳過此篇。")
                            continue
                        print(f"🥷 [變色龍隱形推銷回覆]: {target_reply}")
                    else:
                        if intent_score <= 1:
                            print("⏭️ [海巡過濾] 意圖評分過低或無關，跳過。")
                            continue
                        if direct_kol_copy and not web_ctx:
                            target_reply = direct_kol_copy
                            print(f"📚 [KOL 資料庫直接複用]: {target_reply}")
                        else:
                            target_reply = ai_engine.generate_witty_comment(
                                post_text=p_text,
                                author=p_author,
                                game_name=game_name,
                                persona=persona,
                                config=global_cfg,
                                golden_quotes=golden_quotes,
                                kol_reply_bank=matched_kol_refs,
                                web_context=web_ctx,
                                invite_hint=invite_hint
                            )
                        if not target_reply:
                            print("⚠️ [海巡跳過] 神回覆生成失敗，寧缺勿濫跳過此篇。")
                            continue
                        print(f"💬 [最新貼文聊天神回覆]: {target_reply}")

                    # 3. 執行發布
                    post_res = await post_thread_reply(page, p_url, target_reply)
                    
                    log_entry = {
                        "post_url": p_url,
                        "author": p_author,
                        "keyword": kw,
                        "post_snippet": p_text[:120],
                        "comment_text": target_reply,
                        "is_sales_lead": is_lead,
                        "intent_score": intent_score,
                        "pain_point": pain_point,
                        "status": "success" if post_res["success"] else "failed",
                        "error": post_res.get("error")
                    }
                    log_comment_action(acc_id, log_entry)
                    if is_lead and post_res["success"]:
                        social_seller.log_sales_lead(acc_id, log_entry)
                    replied_urls.add(p_url.lower())

                    if post_res["success"]:
                        commented_this_run += 1
                        results.append(log_entry)
                        upsert_thread_conversation(
                            acc_id=acc_id,
                            post_url=p_url,
                            op_author=p_author,
                            original_post=p_text,
                            new_turns=[
                                {"role": "user", "author": p_author, "text": p_text[:250]},
                                {"role": "me", "author": threads_username or acc_id, "text": target_reply},
                            ],
                            promo_sent=_promo_detected_in_text(target_reply),
                        )
                        print(f"🎉 [海巡成功] 本次已留言 {commented_this_run}/{max_comments}")

                        # 兩則留言間的安全間隔 (12 ~ 20 秒)
                        if commented_this_run < max_comments:
                            sleep_sec = random.randint(12, 20)
                            print(f"⏳ 安全擬真等待 {sleep_sec} 秒後繼續下一次巡邏...")
                            await asyncio.sleep(sleep_sec)
                    else:
                        print(f"⚠️ [海巡跳過] 貼文留言未成功 ({post_res.get('error')})，繼續搜尋下一則候選貼文...")

        finally:
            await browser.close()

    # 更新帳號最後留言時間
    if commented_this_run > 0:
        data = account_manager.load_data()
        for a in data.get("accounts", []):
            if a["id"] == acc_id:
                a["last_comment_time"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                break
        account_manager.save_data(data)

    return {
        "success": True,
        "commented_count": commented_this_run,
        "results": results,
        "today_total": today_count + commented_this_run
    }

def run_threads_patrol(acc_id: str, max_comments: int = 2) -> dict:
    """同步包裝函數供外部 API 或排程呼叫"""
    return asyncio.run(run_threads_patrol_async(acc_id, max_comments))

if __name__ == '__main__':
    # 測試執行單次海巡 (限制 1 則測試)
    res = run_threads_patrol("acc_primary", max_comments=1)
    print("\n執行結果:", json.dumps(res, ensure_ascii=False, indent=2))
