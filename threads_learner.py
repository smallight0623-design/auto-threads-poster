import os
import sys
import json
import time
import random
import urllib.parse
import datetime
import asyncio
from playwright.async_api import async_playwright
import requests

import account_manager

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv_if_needed():
    """載入本地 .env（僅在環境變數尚未設定時補齊，不覆蓋 GitHub Secrets）"""
    env_path = os.path.join(BASE_DIR, ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and not os.getenv(k):
                    os.environ[k] = v
    except Exception:
        pass


def get_taiwan_today_str() -> str:
    tz_tw = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz_tw).strftime("%Y-%m-%d")


def get_kb_path(acc_id: str) -> str:
    acc_dir = os.path.join(BASE_DIR, "accounts", acc_id)
    os.makedirs(acc_dir, exist_ok=True)
    return os.path.join(acc_dir, "viral_knowledge_base.json")


def load_knowledge_base(acc_id: str) -> dict:
    fpath = get_kb_path(acc_id)
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
                data.setdefault("golden_comments", [])
                data.setdefault("kol_reply_bank", [])
                data.setdefault("viral_topic_seeds", [])
                data.setdefault("posting_techniques", [])
                data.setdefault("last_learned_at", "")
                data.setdefault("last_learned_date", "")
                return data
        except Exception:
            pass
    return {
        "golden_comments": [],
        "kol_reply_bank": [],
        "viral_topic_seeds": [],
        "posting_techniques": [],
        "last_learned_at": "",
        "last_learned_date": ""
    }


def save_knowledge_base(acc_id: str, kb: dict):
    fpath = get_kb_path(acc_id)
    # 精煉機制：確保資料庫不被撐爆，最多保留 150 則金句、200 則 KOL 討論學習庫、50 則選題種子、60 條發文技巧
    kb["golden_comments"] = kb.get("golden_comments", [])[-150:]
    kb["kol_reply_bank"] = kb.get("kol_reply_bank", [])[-200:]
    kb["viral_topic_seeds"] = kb.get("viral_topic_seeds", [])[-50:]
    kb["posting_techniques"] = kb.get("posting_techniques", [])[-60:]
    kb["last_learned_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    kb["last_learned_date"] = get_taiwan_today_str()
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(kb, f, indent=2, ensure_ascii=False)


def find_matching_kol_replies(post_text: str, kb: dict, top_k: int = 4) -> tuple:
    """
    從已學習的 Threads 主流 KOL 回覆資料庫 (kol_reply_bank) 與高讚金句庫檢索最適合回覆參考。
    回傳: (direct_copy_text_or_None, top_matched_references_list)
    當情境關鍵字高度吻合且標記 can_copy_verbatim=True 時，支援直接照抄回覆。
    """
    text_lower = (post_text or "").lower()
    bank = kb.get("kol_reply_bank") or []
    scored = []

    for entry in bank:
        reply_txt = (entry.get("reply_text") or "").strip()
        if not reply_txt:
            continue
        kws = [str(k).strip().lower() for k in (entry.get("topic_keywords") or []) if k and len(str(k).strip()) >= 2]
        trigger = (entry.get("trigger_context") or "").lower()

        kw_hits = sum(1 for k in kws if k in text_lower)
        # 輔助比對 trigger_context 中的連續 2 字片段
        ctx_hits = 0
        if trigger:
            for i in range(max(0, len(trigger) - 1)):
                seg = trigger[i:i + 2]
                if seg.strip() and len(seg.strip()) == 2 and seg in text_lower:
                    ctx_hits += 1

        score = kw_hits * 3 + min(ctx_hits, 4)
        if score > 0:
            scored.append((score, kw_hits, entry))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    matched_refs = [item[2] for item in scored[:top_k]]

    direct_copy = None
    if scored:
        best_score, best_kw_hits, best_entry = scored[0]
        if best_entry.get("can_copy_verbatim") and best_kw_hits >= 2 and best_score >= 7:
            direct_copy = best_entry.get("reply_text", "").strip()

    if not matched_refs and bank:
        matched_refs = bank[-top_k:]

    return direct_copy, matched_refs


def should_run_daily_learning(acc_id: str) -> bool:
    """檢查今日 (台灣時間) 是否尚未執行高強度衝浪學習"""
    kb = load_knowledge_base(acc_id)
    return kb.get("last_learned_date", "") != get_taiwan_today_str()


async def _human_scroll_and_collect(page, target_url: str, label: str, scroll_rounds: int = 4, max_links: int = 10) -> tuple:
    """模擬真實人類滑動瀏覽 Threads 動態並收集貼文全文與互動連結"""
    print(f"🏄 [Threads 衝浪學習] 前往 {label}: {target_url}")
    try:
        await page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
        await asyncio.sleep(random.uniform(2.5, 4.0))
    except Exception as e:
        print(f"⚠️ [Threads 衝浪學習] {label} 載入警告: {e}")

    collected_snippets = []
    seen_texts = set()
    post_links = []
    seen_links = set()

    for round_idx in range(scroll_rounds):
        batch = await page.evaluate(r'''() => {
            const posts = [];
            const links = [];
            const containers = Array.from(document.querySelectorAll('div[data-pressable-container="true"], article, div[role="article"]'));
            for (const c of containers) {
                const txt = (c.innerText || '').trim();
                if (txt.length >= 20) {
                    posts.push(txt.slice(0, 400));
                }
                const a = c.querySelector('a[href*="/post/"]');
                if (a && a.href) {
                    const m = a.href.match(/(https:\/\/(www\.)?threads\.(net|com)\/@[^\/]+\/post\/[a-zA-Z0-9_\-]+)/);
                    if (m) links.push(m[1].replace('threads.com', 'threads.net'));
                }
            }
            return { posts, links };
        }''')

        for ptxt in batch.get("posts", []):
            key = ptxt[:60]
            if key not in seen_texts:
                seen_texts.add(key)
                collected_snippets.append(ptxt)
        for lnk in batch.get("links", []):
            if lnk not in seen_links:
                seen_links.add(lnk)
                post_links.append(lnk)

        # 模擬人類滾輪滑動與閱讀停頓
        scroll_px = random.randint(550, 950)
        await page.mouse.wheel(0, scroll_px)
        await asyncio.sleep(random.uniform(1.8, 3.4))

    print(f"👀 [{label}] 擬真滑動 {scroll_rounds} 輪，瀏覽 {len(collected_snippets)} 篇貼文，擷取 {len(post_links)} 個貼文連結")
    return collected_snippets, post_links[:max_links]


async def browse_and_extract_threads_discussions(page, keyword: str, max_posts: int = 3) -> list:
    """深入 Threads 瀏覽特定關鍵字，像人類一樣滑貼文並抓取熱門貼文及底下精彩留言"""
    encoded_kw = urllib.parse.quote(keyword)
    search_url = f"https://www.threads.net/search?q={encoded_kw}&serp_type=default"
    _, post_links = await _human_scroll_and_collect(page, search_url, f"關鍵字「{keyword}」", scroll_rounds=3, max_links=max_posts + 3)

    print(f"🔍 [Threads 學習雷達] 深入前 {max_posts} 篇高互動討論串萃取寫法與神回覆...")
    discussions = []

    for p_url in post_links[:max_posts]:
        try:
            print(f"  ➔ 深入閱讀: {p_url}")
            await page.goto(p_url, wait_until="domcontentloaded", timeout=20000)
            await asyncio.sleep(random.uniform(2.0, 3.5))
            await page.mouse.wheel(0, random.randint(350, 650))
            await asyncio.sleep(random.uniform(1.0, 2.0))

            discussion_data = await page.evaluate(r'''() => {
                const articles = Array.from(document.querySelectorAll('div[data-pressable-container="true"], article, div[role="article"]'));
                if (articles.length === 0) return null;

                const mainPost = articles[0];
                // 保留換行結構以便分析排版格式！
                const mainText = (mainPost.innerText || "").trim().slice(0, 450);

                const comments = [];
                for (let i = 1; i < Math.min(articles.length, 10); i++) {
                    const cText = (articles[i].innerText || "").replace(/\s+/g, ' ').trim();
                    if (cText.length > 3 && cText.length < 220) {
                        comments.push(cText.slice(0, 160));
                    }
                }

                return { mainText, comments };
            }''')

            if discussion_data and discussion_data.get("mainText"):
                discussions.append({
                    "url": p_url,
                    "keyword": keyword,
                    "source_kol": "",
                    "main_text": discussion_data["mainText"],
                    "raw_comments": discussion_data.get("comments", [])
                })
        except Exception as pe:
            print(f"  ⚠️ 探訪貼文 {p_url} 例外: {pe}")
            continue

    return discussions


async def browse_kol_accounts_and_discussions(page, kol_handles: list, max_posts_per_kol: int = 2) -> list:
    """
    鎖定使用者指定的主流 Threads 帳號 (@handle)，前往主頁瀏覽並深讀其最新貼文與底下留言討論，
    將高品質回覆對話收入知識庫，作為訓練與直接照抄回答之依據。
    """
    clean_handles = [h.lstrip("@").strip() for h in (kol_handles or []) if h and str(h).strip()]
    if not clean_handles:
        return []

    kol_discussions = []
    for handle in clean_handles:
        profile_url = f"https://www.threads.net/@{handle}"
        _, post_links = await _human_scroll_and_collect(
            page, profile_url, f"主流 KOL @{handle}", scroll_rounds=3, max_links=max_posts_per_kol + 2
        )
        # 確保抓到該 KOL 自己的貼文連結
        own_links = [lnk for lnk in post_links if f"/@{handle.lower()}/" in lnk.lower()]
        target_links = (own_links or post_links)[:max_posts_per_kol]

        for p_url in target_links:
            try:
                print(f"  🎓 [KOL 學習] 深讀 @{handle} 討論串: {p_url}")
                await page.goto(p_url, wait_until="domcontentloaded", timeout=20000)
                await asyncio.sleep(random.uniform(2.0, 3.0))
                await page.mouse.wheel(0, random.randint(450, 750))
                await asyncio.sleep(random.uniform(1.0, 1.8))

                discussion_data = await page.evaluate(r'''() => {
                    const articles = Array.from(document.querySelectorAll('div[data-pressable-container="true"], article, div[role="article"]'));
                    if (articles.length === 0) return null;
                    const mainText = (articles[0].innerText || "").trim().slice(0, 500);
                    const comments = [];
                    for (let i = 1; i < Math.min(articles.length, 15); i++) {
                        const cText = (articles[i].innerText || "").replace(/\s+/g, ' ').trim();
                        if (cText.length > 3 && cText.length < 240) {
                            comments.push(cText.slice(0, 180));
                        }
                    }
                    return { mainText, comments };
                }''')

                if discussion_data and discussion_data.get("mainText"):
                    kol_discussions.append({
                        "url": p_url,
                        "keyword": f"KOL @{handle}",
                        "source_kol": f"@{handle}",
                        "main_text": discussion_data["mainText"],
                        "raw_comments": discussion_data.get("comments", [])
                    })
            except Exception as pe:
                print(f"  ⚠️ 探訪 KOL 討論串 {p_url} 例外: {pe}")
                continue
        await asyncio.sleep(random.uniform(1.0, 2.0))

    return kol_discussions


def distill_golden_insights_with_ai(discussions: list, home_feed_samples: list, game_name: str, config: dict) -> dict:
    """
    調用 AI 對採集到的首頁動態與討論串進行深度學習提煉：
    1. 發文技巧與排版格式 (posting_techniques)
    2. 高情商自然神回覆 (golden_comments)
    3. 爆款選題種子 (viral_topic_seeds)
    4. 今日學習過程摘要 (learning_summary)
    """
    if not discussions and not home_feed_samples:
        return {"posting_techniques": [], "golden_comments": [], "viral_topic_seeds": [], "learning_summary": ""}

    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.relayrouter.ai/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = os.getenv("AI_MODEL") or config.get("AI_MODEL", "gemini-3.5-flash-lite")

    feed_block = "\n---\n".join(home_feed_samples[:10]) if home_feed_samples else "（無）"
    formatted_samples = []
    for d in discussions:
        kol_tag = f"｜主流帳號:{d.get('source_kol')}" if d.get("source_kol") else ""
        s = f"【來源：{d['keyword']}{kol_tag}｜原貼文（含換行排版）】：\n{d['main_text']}\n【下方真實留言】：\n"
        for c in d["raw_comments"][:8]:
            s += f"  - {c}\n"
        formatted_samples.append(s)
    disc_block = "\n===\n".join(formatted_samples) if formatted_samples else "（無）"

    prompt = f"""
你是一位專門研究台灣 Threads 演算法與爆紅文案的資深社群操盤手。
今天你像真實人類一樣高強度滑了 Threads 首頁、主流【{game_name}】KOL 討論串與相關熱門串，以下是你的真實瀏覽樣本：

【一、Threads 首頁演算法推薦爆文樣本（觀察大家的開頭鉤子與排版格式）】：
{feed_block}

【二、主流 KOL 與主題討論串／留言區互動實況】：
{disc_block}

【你的深度學習任務】：
1. **發文技巧與格式（posting_techniques）**：觀察首頁與熱門貼文，提煉 2~3 個具體可複製的「開頭第一句鉤子（Hook）、換行排版節奏、互動誘發結構」，說明為什麼這樣寫容易留住人滑下去。
2. **自然回覆神句（golden_comments）**：從留言區挑出 2~4 個「完全沒有 AI 味、自然像真人朋友」的幽默/共鳴回覆，抽象出適用情境與回覆模板。
3. **主流帳號回覆資料庫（kol_reply_bank）**：從主流帳號貼文與留言區互動中，萃取出 3~6 筆最值得收錄的「情境 Q&A / 接梗範例」，附帶 2~4 個觸發關鍵字 (`topic_keywords`) 與是否適合在同樣情境直接照抄 (`can_copy_verbatim`)，作為未來海巡回覆的訓練／直接照抄回答資料庫。
4. **爆款選題種子（viral_topic_seeds）**：歸納今天大家最熱衷討論的 2~3 個話題焦點與切入角度。
5. **今日學習總結（learning_summary）**：用 2~3 句簡潔白話跟老闆匯報今天滑文的心得與明天發文/回覆的微調建議。

【輸出規格（必須且僅能以 JSON 回傳）】：
{{
  "posting_techniques": [
    {{
      "pattern_name": "技巧名稱 (如：反差吐槽開頭 + 三行留白)",
      "format_example": "排版或句型結構範例",
      "why_it_works": "為什麼演算法跟真人喜歡看 (25字內)"
    }}
  ],
  "golden_comments": [
    {{
      "scenario": "適用情境",
      "quote": "精煉自然回覆",
      "category": "毒舌吐槽 / 自嘲共鳴 / 幽默接梗 / 獵友互助",
      "punchline_power": 9
    }}
  ],
  "kol_reply_bank": [
    {{
      "source_kol": "@主流帳號或討論串",
      "trigger_context": "適用的提問/吐槽/討論情境描述",
      "topic_keywords": ["關鍵字1", "關鍵字2", "關鍵字3"],
      "reply_text": "學到的高品質自然回覆（或實用回答句）",
      "can_copy_verbatim": true,
      "category": "實用解惑 / 聊天接梗 / 共鳴吐槽"
    }}
  ],
  "viral_topic_seeds": [
    {{
      "topic": "核心選題",
      "why_viral": "爆紅原因",
      "angle": "建議切入角度"
    }}
  ],
  "learning_summary": "給老闆的今日學習過程與明日調整建議（60~120字）"
}}
"""
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": primary_model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.35}

    for attempt in range(2):
        try:
            res = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=35)
            if res.status_code == 200:
                import re
                c = res.json()["choices"][0]["message"]["content"]
                match = re.search(r"\{.*\}", c, re.DOTALL)
                if match:
                    return json.loads(match.group(0))
        except Exception as e:
            print(f"⚠️ [AI 提煉異常] 第 {attempt+1} 次嘗試失敗: {e}")
            if attempt == 0:
                time.sleep(2)

    return {"posting_techniques": [], "golden_comments": [], "viral_topic_seeds": [], "learning_summary": ""}


def send_discord_learning_report(webhook_url: str, report: dict) -> bool:
    """將每日 Threads 衝浪學習報告推播到指定的 Discord 頻道"""
    if not webhook_url:
        print("ℹ️ 未設定 DISCORD_WEBHOOK_URL，略過 Discord 推播。")
        return False

    techniques = report.get("new_techniques", [])
    comments = report.get("new_comments", [])
    topics = report.get("new_topics", [])

    tech_lines = []
    for t in techniques[:3]:
        tech_lines.append(f"• **{t.get('pattern_name', '技巧')}**：{t.get('why_it_works', '')}\n  ↳ 範例：`{str(t.get('format_example', ''))[:90]}`")
    tech_text = "\n".join(tech_lines) if tech_lines else "今日持續累積首頁排版樣本中。"

    cmt_lines = []
    for c in comments[:4]:
        cmt_lines.append(f"• 【{c.get('scenario', '情境')}】➔ 「{c.get('quote', '')}」")
    cmt_text = "\n".join(cmt_lines) if cmt_lines else "今日未新增新金句，沿用現有高讚語氣庫。"

    topic_lines = []
    for tp in topics[:3]:
        topic_lines.append(f"• **{tp.get('topic', '')}** — {tp.get('angle', '')}")
    topic_text = "\n".join(topic_lines) if topic_lines else "持續鎖定遊戲社群最新話題。"

    summary = report.get("learning_summary") or "已完成本日高強度滑文與互動語氣觀察，知識庫已同步更新。"

    embed = {
        "title": f"📚 Threads 每日衝浪學習報告（{get_taiwan_today_str()}）",
        "description": f"**今日學習總結**：{summary}",
        "color": 0x5865F2,
        "fields": [
            {
                "name": "🏄 今日擬真衝浪軌跡",
                "value": (
                    f"• 首頁動態瀏覽：**{report.get('home_posts_browsed', 0)}** 篇\n"
                    f"• 主流 KOL／主題討論串深讀：**{report.get('discussions_analyzed', 0)}** 串\n"
                    f"• 新收錄 7 天冷卻爆文：**+{report.get('vault_posts_collected', 0)}** 篇\n"
                    f"• 累計知識庫：**{report.get('total_techniques', 0)}** 條發文技巧 / **{report.get('total_golden_comments', 0)}** 則自然金句 / **{report.get('total_kol_replies', 0)}** 筆 KOL 回覆"
                ),
                "inline": False
            },
            {
                "name": "✍️ 學到的爆款發文技巧與格式",
                "value": tech_text[:1000],
                "inline": False
            },
            {
                "name": "💬 學到的自然回覆與接梗",
                "value": cmt_text[:1000],
                "inline": False
            },
            {
                "name": "🔥 今日觀察熱門選題",
                "value": topic_text[:1000],
                "inline": False
            }
        ],
        "footer": {
            "text": f"Auto Threads AI 操盤手 ｜ 帳號：{report.get('account_name', 'acc_primary')}"
        }
    }

    try:
        resp = requests.post(webhook_url, json={"embeds": [embed]}, timeout=15)
        if resp.status_code in (200, 204):
            print("✅ [Discord 推播] 每日學習報告已成功送達 Discord 頻道！")
            return True
        else:
            print(f"⚠️ [Discord 推播] 回傳非預期狀態碼 {resp.status_code}: {resp.text}")
            return False
    except Exception as e:
        print(f"❌ [Discord 推播] 傳送失敗: {e}")
        return False


async def run_daily_threads_learning(acc_id: str = "acc_primary", keywords: list = None, notify_discord: bool = True) -> dict:
    """
    執行每日 Threads 高強度衝浪自主學習巡視：
    1. 像人類一樣滑 Threads 首頁動態 + 關鍵字熱門串
    2. 萃取發文技巧/排版格式、自然回覆神句與爆款選題
    3. 存入知識庫並主動將學習過程回報至 Discord
    """
    _load_dotenv_if_needed()
    acc = account_manager.get_account(acc_id)
    if not acc:
        return {"success": False, "error": f"找不到帳號 {acc_id}"}

    session_file = account_manager.get_account_session_path(acc_id)
    if not session_file or not os.path.exists(session_file):
        return {"success": False, "error": "無有效 session.json"}

    game_name = acc.get("game_name", "遊戲")
    if not keywords:
        keywords = acc.get("comment_keywords") or ([game_name] if game_name else ["傳說對決", "AoV"])

    cfg = account_manager.get_global_settings()
    target_threads_kols = acc.get("target_threads_kols") or []
    viral_vault_min_likes = int(acc.get("viral_vault_min_likes") or 80)
    viral_vault_cooldown_days = int(acc.get("viral_vault_cooldown_days") or 7)

    home_samples = []
    all_discussions = []
    captured_hot_posts = []

    import threads_scraper
    import threads_viral_vault
    import proxy_browser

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
            # 0. 先做 Session 健康檢查（失效立刻熔斷推警報）
            await page.goto("https://www.threads.net/", wait_until="domcontentloaded", timeout=25000)
            await asyncio.sleep(3)
            is_ok, reason = await proxy_browser.check_meta_session_health(page, "threads")
            if not is_ok:
                print(f"🚨 [Threads 學習熔斷] {reason}")
                proxy_browser.send_discord_alert(
                    "🚨 Threads Session 失效警報（每日學習已熔斷）",
                    f"帳號：{acc_id}\n偵測原因：{reason}\n請至總部網站「固定 IP 安全登入中心」重新登入。"
                )
                return {"success": False, "session_invalid": True, "error": reason}

            # 1. 高強度衝浪第一步：像人類一樣滑 Threads 首頁動態，吸收爆款排版與節奏
            home_samples, _ = await _human_scroll_and_collect(
                page, "https://www.threads.net/", "Threads 首頁推薦動態", scroll_rounds=5, max_links=8
            )
            await asyncio.sleep(random.uniform(1.5, 3.0))

            # 2. 鎖定使用者指定的主流 Threads KOL 帳號，深讀其貼文＋留言討論並收錄高讚熱門貼文進 7 天冷卻庫
            if target_threads_kols:
                print(f"🎓 [KOL 定向學習] 準備學習 {len(target_threads_kols)} 個指定主流 Threads 帳號...")
                kol_disc = await browse_kol_accounts_and_discussions(page, target_threads_kols, max_posts_per_kol=2)
                all_discussions.extend(kol_disc)
                for kol_h in target_threads_kols[:5]:
                    try:
                        await page.goto(f"https://www.threads.net/@{kol_h.lstrip('@').strip()}", wait_until="domcontentloaded", timeout=20000)
                        await asyncio.sleep(2.0)
                        hot_k = await threads_scraper._extract_threads_posts_from_page(
                            page, min_likes=viral_vault_min_likes, required_handle=kol_h
                        )
                        captured_hot_posts.extend(hot_k)
                    except Exception:
                        pass

            # 3. 高強度衝浪第三步：深入關鍵字討論串看原PO寫法與留言互動 ＋ 同步收錄 Threads 熱門貼文進 7 天冷卻庫
            for kw in keywords[:3]:
                disc = await browse_and_extract_threads_discussions(page, kw, max_posts=2)
                all_discussions.extend(disc)
                try:
                    encoded_kw = urllib.parse.quote(kw)
                    await page.goto(f"https://www.threads.net/search?q={encoded_kw}&serp_type=default", wait_until="domcontentloaded", timeout=20000)
                    await asyncio.sleep(2.5)
                    hot_posts = await threads_scraper._extract_threads_posts_from_page(page, min_likes=viral_vault_min_likes)
                    captured_hot_posts.extend(hot_posts)
                except Exception:
                    pass
                await asyncio.sleep(random.uniform(1.5, 2.5))
        finally:
            await browser.close()

    vault_added = 0
    if captured_hot_posts:
        vault_added = threads_viral_vault.collect_viral_threads_to_vault(
            acc_id, captured_hot_posts, min_likes=viral_vault_min_likes, cooldown_days=viral_vault_cooldown_days
        )

    print(f"📊 [學習提煉中] 首頁瀏覽 {len(home_samples)} 篇 ＋ 深入 {len(all_discussions)} 串討論 ＋ 新收錄冷卻爆文 {vault_added} 篇，調用 AI 提煉...")
    distilled = distill_golden_insights_with_ai(all_discussions, home_samples, game_name, cfg)

    kb = load_knowledge_base(acc_id)
    new_techniques = distilled.get("posting_techniques", [])
    new_comments = distilled.get("golden_comments", [])
    new_kol_replies = distilled.get("kol_reply_bank", [])
    new_topics = distilled.get("viral_topic_seeds", [])
    learning_summary = distilled.get("learning_summary", "")

    existing_patterns = set(t.get("pattern_name", "").strip() for t in kb.get("posting_techniques", []))
    for t in new_techniques:
        pn = t.get("pattern_name", "").strip()
        if pn and pn not in existing_patterns:
            t["learned_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            kb["posting_techniques"].append(t)
            existing_patterns.add(pn)

    existing_quotes = set(c.get("quote", "").strip() for c in kb.get("golden_comments", []))
    for item in new_comments:
        q = item.get("quote", "").strip()
        if q and q not in existing_quotes:
            item["learned_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            kb["golden_comments"].append(item)
            existing_quotes.add(q)

    existing_kol_replies = set(r.get("reply_text", "").strip() for r in kb.get("kol_reply_bank", []))
    for kr in new_kol_replies:
        rt = (kr.get("reply_text") or "").strip()
        if rt and rt not in existing_kol_replies:
            kr["learned_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            kb["kol_reply_bank"].append(kr)
            existing_kol_replies.add(rt)

    existing_topics = set(t.get("topic", "").strip() for t in kb.get("viral_topic_seeds", []))
    for t in new_topics:
        tp = t.get("topic", "").strip()
        if tp and tp not in existing_topics:
            t["learned_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            kb["viral_topic_seeds"].append(t)
            existing_topics.add(tp)

    save_knowledge_base(acc_id, kb)
    print(f"🎉 [學習完成] 知識庫已更新！技巧: {len(kb['posting_techniques'])} 條，金句: {len(kb['golden_comments'])} 條，KOL 回覆庫: {len(kb['kol_reply_bank'])} 條，冷卻爆文+{vault_added}")

    result = {
        "success": True,
        "account_name": acc.get("name", acc_id),
        "home_posts_browsed": len(home_samples),
        "discussions_analyzed": len(all_discussions),
        "new_techniques_added": len(new_techniques),
        "new_comments_added": len(new_comments),
        "new_kol_replies_added": len(new_kol_replies),
        "new_topics_added": len(new_topics),
        "vault_posts_collected": vault_added,
        "total_techniques": len(kb["posting_techniques"]),
        "total_golden_comments": len(kb["golden_comments"]),
        "total_kol_replies": len(kb["kol_reply_bank"]),
        "total_topic_seeds": len(kb["viral_topic_seeds"]),
        "new_techniques": new_techniques,
        "new_comments": new_comments,
        "new_topics": new_topics,
        "learning_summary": learning_summary
    }

    if notify_discord:
        webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
        discord_ok = send_discord_learning_report(webhook_url, result)
        result["discord_notified"] = discord_ok

    return result


if __name__ == '__main__':
    res = asyncio.run(run_daily_threads_learning("acc_primary"))
    print("\n學習成果報告:", json.dumps(res, ensure_ascii=False, indent=2))
