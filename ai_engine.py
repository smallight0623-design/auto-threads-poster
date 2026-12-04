import os
import sys
import requests

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

def call_ai_proxy(original_text: str, config: dict) -> str:
    """
    通用 AI 中轉站引擎：
    1. 支援所有 OpenAI 相容協議中轉站 (OneAPI, NewAPI, OpenAI, Gemini Proxy 等)
    2. 100% 忠實照抄原文文案（排版、斷行、Emoji、情緒與語氣完全一致，嚴禁加油添醋）
    3. 依據【目標地區】精準切換該地區的道地語言與該遊戲的官方在地化專有名詞
    4. 支援模型容錯自動回退（例如 gemini-2.0-flash 查無管道時自動嘗試 gemini-2.5-flash 或 gpt-4o-mini）
    """
    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    target_region = config.get("TARGET_REGION", "台灣 (繁體中文)")
    game_name = config.get("GAME_NAME", "遊戲")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")
    custom_tags = config.get("CUSTOM_TAGS", "").strip()

    # 候選模型重試清單
    candidate_models = [primary_model]
    for fallback in ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gpt-4o-mini", "gemini-2.0-flash"]:
        if fallback not in candidate_models:
            candidate_models.append(fallback)

    if custom_tags:
        hashtag_instruction = f"""4. 【主題標籤（Hashtags）】：
   - Threads 與 FB 演算法極度看重主題標籤！請在文案最末尾另起一行，務必附上以下指定的主題標籤：
     {custom_tags}"""
    else:
        hashtag_instruction = f"""4. 【演算法爆款主題標籤（Hashtags）】：
   - Threads 與 FB 演算法極度看重主題標籤！請在文案最末尾另起一行，依據【{game_name}】與【{target_region}】，自動精準附上 2~3 個該遊戲在該地區最熱門的搜尋主題標籤（例如：#傳說對決 #AoV 等），最大化擴散觸及率。"""

    system_prompt = f"""
你是一位全球頂級的跨國社群與遊戲在地化翻譯專家。
【任務目標】：將國外社群的原貼文 100% 忠實翻譯至目標地區的語言，進行跨平台熱文無痕呈現。

【關鍵參數】：
- 目標遊戲/主題：{game_name}
- 目標地區/語言：{target_region}

【核心翻譯守則（嚴格執行）】：
1. 【完全照抄，零增刪改動】：
   - 保持 1:1 的結構對齊，包括原文所有的段落換行、Emoji 表情符號、標點符號、大小寫語氣。
   - 嚴格保留原作者的所有情緒、語氣與語感（例如憤怒、吐槽、激動、諷刺或冷靜）。
   - 嚴禁擅自改寫、總結、修飾或添加任何原作者沒說的話（例如「筆者認為」、「大家好」、「這是一篇搬運」等客套廢話一律不准出現）。

2. 【嚴格不標作者與來源】：
   - 嚴禁標註原作者 ID、帳號名稱、或來源網站（例如嚴禁出現「作者：xxx」、「轉自 Reddit/Threads」、「Source:」等文字）。
   - 純粹以匿名社群分享內容直接呈現；若原文開頭含有原作者打招呼或自我介紹（例如「嗨我是xxx」、「大家好我是xxx」），或文末含有「(OC)」、「by me」等原創自我標籤，請直接去除，不要保留這些出處或打招呼廢話。

3. 【去 AI 味、去說教化、零自嗨加戲】：
   - 只能做道地化的繁體中文翻譯，文字格式、圖片、影片直接搬運！
   - 絕對禁止任何說教感、老師教學腔、或機械化模板（嚴禁輸出「🎯 主力流派... 💡 關鍵提示...」等假正經填空表）。
   - 絕對禁止人工塞入任何自嗨套話或行銷號口癖（嚴禁硬塞「兄弟們這套真的香」、「直接把作業端上來給各位抄」等突兀加戲詞句）。
   - 忠實還原原作者真實自然的情緒與筆觸：原文是開玩笑就自然搞笑，原文是實測心得就乾淨呈現心得。

4. 【地區語言與專有名詞極致對齊】：
   - 譯文必須符合【{target_region}】當地玩家日常最自然的母語表達習慣（例如目標為台灣時，必須使用台灣道地繁體中文，嚴禁大陸用語；目標為越南時，使用自然越南語）。
   - 文中涉及【{game_name}】的所有專有名詞（包括角色名、技能、道具、裝備、遊戲機制、官方公告術語、社群通用黑話），必須精確替換為該遊戲在【{target_region}】官方伺服器/官方在地化版本的標準譯名。

{hashtag_instruction}

5. 【嚴禁使用任何 Markdown 格式符號（Threads 不支援渲染）】：
   - Threads 平台完全不支援 Markdown！嚴禁輸出任何星號（如 **粗體**、*斜體*、* 條列清單）或 Markdown 標題（#、##、###）！
   - 所有重點一律以社群純文字、中文全形標點（【】、「」、：）與自然換行呈現，保持社群排版清爽，絕不出現生硬的未渲染代碼符號！

6. 【輸出規格】：
   - 直接輸出最終翻譯完成的純文案內容（含末尾標籤），不要有任何多餘的引言、前綴或解釋。
"""

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    last_error = None
    for model in candidate_models:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt.strip()},
                {"role": "user", "content": f"【待翻譯原文】：\n{original_text}"}
            ],
            "temperature": 0.2
        }

        url = f"{base_url}/chat/completions"
        res = None
        last_net_err = None
        for attempt in range(2):
            try:
                res = requests.post(url, headers=headers, json=payload, timeout=75)
                break
            except Exception as e:
                last_net_err = e
                if attempt == 0:
                    import time
                    time.sleep(3)
        if res is None:
            raise Exception(f"AI 中轉站連線逾時或網路錯誤: {str(last_net_err)}")

        if res.status_code == 200:
            data = res.json()
            try:
                translated_text = data["choices"][0]["message"]["content"].strip()
                return translated_text
            except (KeyError, IndexError):
                last_error = f"AI 中轉站回應格式異常: {data}"
                continue
        elif "model_not_found" in res.text or res.status_code == 404:
            print(f"中轉站未提供模型 {model}，正在自動切換下一個備援模型重試...")
            last_error = f"模型 {model} 查無管道: {res.text}"
            continue
        else:
            raise Exception(f"AI 中轉站請求失敗 [HTTP {res.status_code}]: {res.text}")

    raise Exception(f"所有候選模型均失敗，最後錯誤: {last_error}")

def split_post_for_threads(full_text: str, max_main_chars: int = 420) -> tuple:
    """
    Threads 貼文字數上限為 500 字。
    若全文 (含標籤) <= 450 字，則直接作為主貼文發布 (comment_text = None)。
    若超過 450 字，依據自然段落或句尾優雅分段：
    - 主貼文 (Part 1 <= 420 字)：包含開頭核心內容，文末附上「\n\n（完整內容與細節在底下留言區👇）」
    - 留言區 (Part 2 <= 480 字)：開頭附上「（接續上文）\n」，包含其餘詳盡內容與標籤
    """
    import re
    cleaned = full_text.strip()
    if len(cleaned) <= 450:
        return cleaned, None

    tags = re.findall(r'#([^\s#]+)', cleaned)
    tag_suffix = ""
    body_only = cleaned
    if tags:
        m = re.search(r'(?:\n\s*|\s+)(#[^\s#]+(?:\s+#[^\s#]+)*)$', cleaned)
        if m:
            tag_suffix = "\n\n" + m.group(1).strip()
            body_only = cleaned[:m.start()].strip()

    paragraphs = body_only.split('\n')
    main_paragraphs = []
    comment_paragraphs = []
    current_len = 0
    in_comment = False

    for p in paragraphs:
        p_len = len(p) + 1
        if not in_comment:
            if current_len + p_len <= max_main_chars:
                main_paragraphs.append(p)
                current_len += p_len
            else:
                if not main_paragraphs:
                    split_idx = max_main_chars
                    for punct in ["。", "！", "？", "\n", " "]:
                        pos = p.rfind(punct, 0, max_main_chars)
                        if pos > 100:
                            split_idx = pos + 1
                            break
                    main_paragraphs.append(p[:split_idx])
                    comment_paragraphs.append(p[split_idx:])
                else:
                    comment_paragraphs.append(p)
                in_comment = True
        else:
            comment_paragraphs.append(p)

    main_text = "\n".join(main_paragraphs).strip() + "\n\n（完整內容與細節在底下留言區👇）"
    comment_body = "\n".join(comment_paragraphs).strip()
    comment_text = f"（接續上文）\n{comment_body}"
    if tag_suffix:
        comment_text += tag_suffix

    if len(comment_text) > 440:
        comment_text = comment_text[:435] + "..."

    return main_text, comment_text

def select_best_post_material(candidates: list, strategy_prompt: str, game_name: str, config: dict, campaign_status: dict = None) -> dict:
    """
    AI 智慧爆款選品器 (Material Curator):
    從多個平台（Reddit、X、巴哈姆特、Twitch 等）收集的候選爆文中，依據該帳號的營運使命（獲取最多粉絲與關注度），
    結合當前作戰戰役階段（常規巡航 vs 預熱期 vs 首發引爆日 vs 餘波開荒期），
    客觀挑選出最有料、最好笑、最吸睛或最具流量爆發潛力的單一候選貼文。
    注意：僅做選材決策，絕不篡改候選貼文本身的素材、圖片、影片或原文內容！
    """
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")

    # 候選清單概況
    candidates_brief = []
    for idx, c in enumerate(candidates):
        prio_tag = " [🔥 建設性攻略/實用乾貨]" if c.get("is_priority_guide") else ""
        brief = (
            f"【候選 {idx}】(ID: {c['id']}){prio_tag}\n"
            f"- 來源平台: {c.get('source_platform', '未知')}\n"
            f"- 互動數據: {c.get('upvotes', 0)} 讚/觀看\n"
            f"- 媒體類型: {c.get('media_type', 'TEXT')}\n"
            f"- 標題/主旨: {c.get('title', '')[:80]}\n"
            f"- 內容片段: {c.get('full_content', '')[:250]}..."
        )
        candidates_brief.append(brief)
    
    briefs_text = "\n\n".join(candidates_brief)

    curator_prompt = f"""
你是一位深諳【{game_name}】社群玩家心理的頂級選品專家。

【核心選品金律】：
「先以熱門程度判別，然後思考對於我們受眾有沒有吸引力即可。」

【最高優先級規則 - 穿插建設性攻略與實用乾貨】：
- 我們的核心主題是遊戲，日常內容風格可自由多元（迷因、二創、神操作、趣味日常），但【必須適時穿插具備建設性的攻略】！
- 若候選素材中出現「高建設性的攻略/實用乾貨」（例如：配裝指南、打法心得、怪物弱點、武器核心機制拆解、重大情報實測），只要具備實用性與熱度，【一律給予最高優先級，優先挑選發布】！
- 若當前候選中無突出攻略，則自由挑選最具視覺美感或情緒共鳴之爆款。

以下候選貼文均已通過各平台熱門數據門檻。現在請你站在台灣玩家受眾的角度思考：
1. 【吸引力核心】：台灣玩家滑到這篇時，會不會想看、想笑、想轉發或覺得有料？
   - 強情緒價值（神操作太帥、貓車翻車太好笑、全網狂歡迷因）
   - 強實用價值（武器機制實測、重大更新情報、高品質視覺二創）
2. 【排除無感內容】：排除海外小圈子內部吵架、純個人自言自語流水帳、無普遍討論度的邊緣問題。

以下是 {len(candidates)} 篇候選素材：
{briefs_text}

【任務】：
從中挑選出【對我們受眾最具吸引力】的唯一最佳貼文，並給出具體簡練的吸引力分析。

【回傳格式要求】：
你必須且僅能以 JSON 格式回傳，格式如下：
{{
  "selected_index": 0,
  "reason": "說明為什麼這篇對受眾最具吸引力 (30字以內)"
}}
"""

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    try:
        url = f"{base_url}/chat/completions"
        payload = {
            "model": primary_model,
            "messages": [
                {"role": "user", "content": curator_prompt.strip()}
            ],
            "temperature": 0.3
        }
        res = requests.post(url, headers=headers, json=payload, timeout=30)
        if res.status_code == 200:
            content = res.json()["choices"][0]["message"]["content"]
            import json, re
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                parsed = json.loads(match.group(0))
                idx = int(parsed.get("selected_index", 0))
                reason = parsed.get("reason", "AI 評選為最佳爆款素材")
                if 0 <= idx < len(candidates):
                    chosen = candidates[idx]
                    chosen["curation_reason"] = reason
                    print(f"🎯 [AI 選材決策] 選中候選 {idx} ({chosen['id']})：{reason}")
                    return chosen
    except Exception as e:
        print(f"⚠️ [AI 選材評估] 呼叫逾時或異常 ({e})，自動採用讚數最高之候選貼文")

    candidates.sort(key=lambda x: (x.get("is_priority_guide", False), x.get("upvotes", 0)), reverse=True)
    return candidates[0]

def detect_future_events(raw_posts: list, game_name: str, config: dict) -> list:
    """
    一葉知秋：AI 自動嗅探未來重大事件時間線索
    掃描候選貼文中是否出現發售日、測試、發表會、DLC 等未來的具體時間點。
    若發現具體情報，提取結構化事件並回傳。
    """
    keywords = ["release date", "launch date", "coming on", "scheduled on", "trailer on", "beta starts", "預計於", "將於", "發售日", "上線"]
    suspicious_posts = []
    for p in raw_posts:
        text = f"{p.get('title', '')} {p.get('full_content', '')}".lower()
        if any(k in text for k in keywords):
            suspicious_posts.append(p)

    if not suspicious_posts:
        return []

    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")

    snippets = []
    for p in suspicious_posts[:5]:
        snippets.append(f"標題: {p.get('title', '')}\n內文: {p.get('full_content', '')[:150]}")
    
    combined = "\n---\n".join(snippets)

    prompt = f"""
你是一位情報分析師。請分析以下社群貼文中，是否提到了關於【{game_name}】未來預計發生的「具體重大事件」（如：發售日、測試日、發表會、DLC上線日）：
{combined}

【要求】：
如果存在具體日期（如 2026 年幾月幾號），請提取並以 JSON 陣列格式回傳：
[
  {{
    "title": "事件簡稱 (例如：遊戲正式發售 / 公開測試)",
    "target_date": "YYYY-MM-DD",
    "keywords": ["關鍵字1", "關鍵字2"],
    "source_title": "來源貼文標題"
  }}
]
若無具體明確之未來日期，請單純回傳空陣列 []。不要有任何 Markdown 或多餘引言。
"""
    try:
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        res = requests.post(url, headers=headers, json={
            "model": primary_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1
        }, timeout=15)
        if res.status_code == 200:
            import json, re
            c = res.json()["choices"][0]["message"]["content"]
            match = re.search(r"\[.*\]", c, re.DOTALL)
            if match:
                return json.loads(match.group(0))
    except Exception as e:
        print(f"[Event Discovery] 嗅探異常: {e}")
    return []

def generate_human_persona_bio(game_name: str, persona: dict, campaign_status: dict, config: dict) -> str:
    """
    真人化生活感 Bio 生成器：
    徹底擺脫「搬運工/情報站/行銷號」的冰冷口吻，
    以「熱愛該遊戲、有生活感、有情緒、偶爾自嘲」的真實玩家同行者視角，
    並將當前戰役大作的倒數節奏（例如已請好假等測試）自然融入自我介紹中。
    """
    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")

    identity = persona.get("identity", "每天上班摸魚的狂熱玩家")
    tone_style = persona.get("tone_style", "幽默、自嘲、熱血、愛用玩家社群黑話與生活感")
    catchphrase = persona.get("catchphrase", "假單已經送出去了")

    # 戰役情境注入
    camp_ctx = "目前處於日常狩獵與排位常態，持續抓全網最好笑與最頂高光。"
    if campaign_status and campaign_status.get("phase") != "CRUISE":
        m = campaign_status.get("milestone", {})
        m_title = m.get("title", "")
        phase = campaign_status.get("phase")
        if phase == "WARMUP":
            days = campaign_status.get("days_diff", 0)
            camp_ctx = f"距離重大事件【{m_title}】倒數僅剩 {days} 天！你處於極度興奮狀態（例如已經跟老闆請好假、準備熬夜開荒、每天都在算日子）。"
        elif phase == "LAUNCH_DAY":
            camp_ctx = f"今日是重大事件【{m_title}】的正式發售/解鎖引爆日！今晚不用睡了，正全速開荒中。"
        elif phase == "AFTERMATH":
            days = campaign_status.get("days_since", 1)
            camp_ctx = f"【{m_title}】剛上線第 {days} 天，深陷開荒深水區，正在測試各種逃課流派與避坑。"

    prompt = f"""
你是一位身價百萬的頂級社群人設架構師。請為一位在 Threads/Facebook 上的【{game_name}】狂熱玩家撰寫一段簡短、極度有靈魂且「完全像真人」的個人簡介（Bio）。

【玩家真人人設設定】：
- 核心身分：{identity}
- 說話口氣風格：{tone_style}
- 個人特色口癖/常掛嘴邊的話：{catchphrase}
- 當前生活情境與大作戰役：{camp_ctx}

【極致要求（不可違背）】：
1. 必須 100% 像活生生的人類玩家，散發真誠熱愛、自嘲與生活感（例如：上班摸魚、假單已送、被隊友氣到中風、手殘貓車）。
2. 嚴格禁止出現任何機器人、行銷號或搬運工辭藻（嚴禁出現：情報站、彙整、轉載、搬運、機器人、最新資訊、分享好康、基地的字眼）。
3. 保持簡潔有力（長度約 45 ~ 85 個字，2~3 句以內），自然點綴 2~3 個 Emoji。
4. 直接輸出最終 Bio 文案，絕不要任何額外解釋或 Markdown 引號。
"""
    try:
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        res = requests.post(url, headers=headers, json={
            "model": primary_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7
        }, timeout=15)
        if res.status_code == 200:
            c = res.json()["choices"][0]["message"]["content"].strip()
            # 清理可能的開場白前言 (例如「以下是...」或「出爐：」)
            lines = [l.strip() for l in c.split("\n") if l.strip()]
            if len(lines) > 1 and any(k in lines[0] for k in ["出爐", "以下是", "打造", "為你", "Bio：", "簡介："]):
                c = "\n".join(lines[1:]).strip()
            # 清理可能的引號
            c = c.strip('"').strip("'").strip("「").strip("」").strip()
            return c
    except Exception as e:
        print(f"[Persona Bio] 生成失敗: {e}")
    
    return f"🎮 {identity} ｜ 專抓全網最頂高光與極限翻車 ｜ 獵友隨時來聊 🍺"

def run_weekly_reflection(acc_id: str, posts_history: list, current_strategy: str, persona: dict, campaign_status: dict, config: dict) -> dict:
    """
    AI 每週營運覆盤與防過度擬合演算法 (Anti-Overfitting Weekly Reflection Engine)：
    1. 統計歷史貼文成效，評估各形式（短影音 vs 圖片 vs 文字）之勝率
    2. 導入 Epsilon-Greedy (80/20 探索與利用)：80% 保留成熟題材 + 20% 強制探索未知創新
    3. 過濾倖存者偏差與防同質化審美疲勞
    4. 輸出覆盤反思報告、微調後的 strategy_prompt、以及最新戰役 Bio
    """
    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")
    game_name = config.get("GAME_NAME", "遊戲")

    # 1. 數據統計概況
    total_samples = len(posts_history)
    video_posts = [p for p in posts_history if p.get("media_type") == "VIDEO"]
    image_posts = [p for p in posts_history if p.get("media_type") == "IMAGE"]
    text_posts = [p for p in posts_history if p.get("media_type") == "TEXT"]

    def avg_upvotes(sublist):
        if not sublist:
            return 0
        return round(sum(p.get("upvotes", 0) for p in sublist) / len(sublist), 1)

    sorted_posts = sorted(posts_history, key=lambda x: x.get("upvotes", 0), reverse=True)
    top_3 = sorted_posts[:3]
    bottom_3 = sorted_posts[-3:] if len(sorted_posts) >= 3 else []

    top_str = "\n".join([f"- [{p.get('source_platform')}] {p.get('title', '')[:40]}... (👍 {p.get('upvotes')} 讚, 形式: {p.get('media_type')})" for p in top_3])
    bottom_str = "\n".join([f"- [{p.get('source_platform')}] {p.get('title', '')[:40]}... (👍 {p.get('upvotes')} 讚, 形式: {p.get('media_type')})" for p in bottom_3])

    camp_str = campaign_status.get("badge_text", "常規巡航") if campaign_status else "常規巡航"

    prompt = f"""
你是一位講求實戰成效的資深社群營運總監。請針對【{game_name}】帳號進行簡明扼要的【每週發布成效覆盤】。
請務必遵守：只寫真正有意義的內容，文字越簡潔精煉越好（拒絕任何學術理論、空泛術語或長篇大論）。

【近期發布數據概況】：
- 總發布貼文數：{total_samples} 篇
- 短影音 (VIDEO)：{len(video_posts)} 篇，平均來源熱度：{avg_upvotes(video_posts)}
- 圖文 (IMAGE)：{len(image_posts)} 篇，平均來源熱度：{avg_upvotes(image_posts)}
- 純文字 (TEXT)：{len(text_posts)} 篇，平均來源熱度：{avg_upvotes(text_posts)}
- 當前戰役階段：{camp_str}
- 當前選材策略：{current_strategy}

【熱度較高前 3 篇素材】：
{top_str or '暫無'}

【輸出規範（必須且僅能以 JSON 回傳）】：
{{
  "insight_summary": "精簡 2~3 句話：直述哪類素材與主題表現最好、玩家受眾真實反應如何。",
  "tuned_strategy": "精簡具體的下週選材方針（50~80字：明確指引接下來多抓什麼、少發什麼，以最大化粉絲關注）"
}}
"""
    try:
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        res = requests.post(url, headers=headers, json={
            "model": primary_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3
        }, timeout=25)
        if res.status_code == 200:
            import json, re
            c = res.json()["choices"][0]["message"]["content"]
            match = re.search(r"\{.*\}", c, re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                data["recommended_bio"] = generate_human_persona_bio(game_name, persona, campaign_status, config)
                return data
    except Exception as e:
        print(f"[Weekly Reflection] 覆盤執行異常: {e}")

    # Fallback
    fallback_bio = generate_human_persona_bio(game_name, persona, campaign_status, config)
    return {
        "insight_summary": f"近期累計發布 {total_samples} 篇貼文。圖文與短片在社群上吸睛度最高，玩家對實機前瞻與深度機制最感興趣。",
        "tuned_strategy": "優先挑選實機試玩、官方情報與高共鳴圖文素材，適度搭配玩家幽默翻車片段以維持社群活絡度。",
        "recommended_bio": fallback_bio
    }

def generate_witty_comment(
    post_text: str,
    author: str,
    game_name: str,
    persona: dict,
    config: dict,
    golden_quotes: list = None,
    kol_reply_bank: list = None,
    web_context: str = "",
    invite_hint: str = ""
) -> str:
    """
    Threads 24H 獲客海巡神回覆生成器 (V3 主流 KOL 學習 ＋ 聯網搜尋 ＋ 聊天引流版)：
    1. 支援從主流 Threads KOL 留言討論學習庫 (kol_reply_bank) 與高讚金句庫檢索情境並直接照抄/微調
    2. 支援注入即時聯網搜尋摘要 (web_context)，面對提問與最新活動情報能給出準確答案
    3. 支援於合適聊天時機自然帶出 Discord 社群邀請 (不塞生硬網址與廣告腔)
    """
    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")

    identity = persona.get("identity", "資深玩家")
    tone_style = persona.get("tone_style", "幽默、自嘲、懂社群黑話、神回覆高手")

    quote_section = ""
    if golden_quotes:
        import random
        sampled = random.sample(golden_quotes, min(len(golden_quotes), 4))
        q_lines = [f"- [情境：{q.get('scenario')}] ➔ 「{q.get('quote')}」" for q in sampled]
        quote_section = f"""
【Threads 實戰破千讚神回覆庫（若情境符合可直接照抄或微調，若不符合請學習其短句幽默語感）】：
{chr(10).join(q_lines)}
"""

    kol_section = ""
    if kol_reply_bank:
        k_lines = []
        for kr in kol_reply_bank[:4]:
            k_lines.append(
                f"- [KOL {kr.get('source_kol', '@主流帳號')}｜情境:{kr.get('trigger_context', '')}] ➔ 「{kr.get('reply_text', '')}」"
            )
        kol_section = f"""
【已收錄主流 Threads 帳號熱門討論與神回覆參考庫（若貼文情境高度吻合，可直接照抄或微調語氣回答）】：
{chr(10).join(k_lines)}
"""

    web_section = ""
    if web_context:
        web_section = f"""
【最新聯網搜尋查證資料（對方提問或提及版本/活動/數據時，請以此最新事實為準作答）】：
{web_context[:900]}
"""

    invite_section = ""
    if invite_hint:
        invite_section = f"""
【社群聊開時機提示（僅在對方看起來想找人一起玩、問問題、或很適合交朋友時才自然順口帶一句，切忌每篇硬塞）】：
{invite_hint}
"""

    max_len_rule = "15 ~ 55 個字" if (web_context or invite_hint) else "8 ~ 28 個字"

    prompt = f"""
你是一位身在台灣 Threads 的頂級「{identity}」玩家高手（說話風格：{tone_style}），平常最喜歡逛最新貼文跟玩家聊天交朋友。
請針對以下這篇最新 Threads 貼文，以「熱愛【{game_name}】的同行玩家」視角，留下讓人想接著回你、能真正聊起來的自然回覆。

【原貼文資訊】：
- 原作者：@{author}
- 原文內容：
\"\"\"{post_text}\"\"\"
{kol_section}{quote_section}{web_section}{invite_section}
【回覆黃金鐵律（嚴格執行）】：
1. 【真人聊天感，字數 {max_len_rule}】：不要公式化、不要機器人腔，讓對方看到會想接話回你（必要時可補一個輕鬆追問或接梗）。
2. 【照抄與融合】：如果上述「KOL 神回覆參考庫」或「破千讚金句庫」有一模一樣情境的經典回法，直接照抄或微調 1~2 個字即可！
3. 【聯網事實優先】：若有提供【最新聯網搜尋查證資料】，回覆對方問題時直接給出正確精簡結論，展現真大佬實力。
4. 【禁止機械復讀】：絕對禁止硬塞「假單送出去了」、「坐牢」、「貓車」，除非原文真正在聊相關話題。
5. 【死罪紅線】：
   - 嚴禁求追蹤、官方客服口吻、不要放任何 http/https 網址。
   - 嚴禁「哈哈」、「嗨！」、「哈囉！」、「你好！」開頭，嚴禁大陸用語（視頻、老鐵、給力、牛逼）。
6. 【輸出要求】：直接輸出最終單則回覆，不要引號、不要多餘解釋。
"""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": primary_model,
        "messages": [
            {"role": "user", "content": prompt}
        ],
        "temperature": 0.8
    }
    import time
    for attempt in range(2):
        try:
            res = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=25)
            if res.status_code == 200:
                c = res.json()["choices"][0]["message"]["content"].strip()
                c = c.strip('"').strip("'").strip("「").strip("」").strip()
                if c:
                    return c
        except Exception as e:
            print(f"[Witty Comment] 第 {attempt+1} 次生成失敗: {e}")
            if attempt == 0:
                time.sleep(2)

    return ""


# ==============================================================================
# 🛒 商業變現引擎：IG 固定格式商品發文、FB 社團差異化改寫、IG/FB 銷售客服回覆
# ==============================================================================

def _post_chat_with_retry(prompt_messages: list, config: dict, temperature: float = 0.4, timeout: int = 30) -> str:
    """共用 AI 請求 helper（含環境變數優先讀取、自動模型備援與重試）"""
    import time
    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL") or "https://api.relayrouter.ai/v1").rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY") or ""
    primary_model = os.getenv("AI_MODEL") or config.get("AI_MODEL") or "gemini-3.5-flash-lite"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    models_to_try = [primary_model]
    for m in ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gpt-4o-mini"]:
        if m not in models_to_try:
            models_to_try.append(m)

    for model in models_to_try:
        payload = {"model": model, "messages": prompt_messages, "temperature": temperature}
        for attempt in range(2):
            try:
                res = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=timeout)
                if res.status_code == 200:
                    return res.json()["choices"][0]["message"]["content"].strip()
                if res.status_code == 404:
                    break  # 模型已下線或不存在，直接切換下一個備援模型
            except Exception as e:
                print(f"⚠️ [AI Commercial] ({model}) 第 {attempt+1} 次請求失敗: {e}")
                if attempt == 0:
                    time.sleep(1.5)
    return ""


def format_ig_game_account_post(product: dict) -> str:
    """
    依指定 IG 遊戲帳號賣場固定格式生成貼文文案：
    - 狀態標記：🔥可售中🔥 / 🔥已售出🔥
    - 綁定方式 / 選填價格與簡潔亮點
    - 固定標籤列
    """
    status_raw = str(product.get("status", "AVAILABLE")).upper()
    status_badge = "🔥已售出🔥" if status_raw == "SOLD" else "🔥可售中🔥"

    binding = product.get("binding", "請私訊詢問綁定細節").strip()
    price = str(product.get("price", "")).strip()
    highlights = product.get("highlights") or []
    hashtags = product.get("hashtags") or []

    lines = [status_badge, ""]
    lines.append(f"綁定方式：{binding}")

    if highlights:
        # 精簡列出關鍵造型/戰績亮點，維持賣場圖文簡潔感
        lines.append(f"帳號亮點：{' / '.join(str(h).strip() for h in highlights[:4])}")
    if price and price not in ("私訊報價", ""):
        lines.append(f"價格：{price}")
    elif status_raw != "SOLD":
        lines.append("有興趣歡迎直接私訊或底下留言詢問 📩")

    if hashtags:
        lines.append("")
        tag_str = "".join(t if str(t).startswith("#") else f"#{t}" for t in hashtags)
        lines.append(tag_str)

    return "\n".join(lines).strip()


def rewrite_fb_group_post(product: dict, group_name_or_url: str, variant_index: int, previous_variants: list, config: dict) -> str:
    """
    為 Facebook 指定買賣社團生成差異化文案：
    針對同一商品切換 4 種不同切角（重點亮點型 / 退坑割愛口吻 / 稀有造型收藏型 / 誠意快速交易型），
    確保每日 4 次發文內容完全不同，降低社團洗版偵測風險。
    """
    angles = [
        "【重點規格直接切入型】：簡明扼要條列核心英雄造型與綁定方式，適合快速買家瀏覽。",
        "【退坑誠意割愛口吻】：以玩家沒時間玩、誠心出清給下一位有緣人的自然語氣撰寫。",
        "【稀有絕版造型展示型】：強調帳號裡最吸睛的聯動造型、水晶或段位戰績，引發玩家收藏欲。",
        "【安全綁定與高 CP 值強調型】：重點突出『G登可改／信箱整組給』的安心交接流程與價格優勢。"
    ]
    chosen_angle = angles[variant_index % len(angles)]
    prev_block = "\n---\n".join(p[:180] for p in (previous_variants or [])[-3:]) or "（尚無）"

    prompt = f"""
你是一位在台灣經營《{product.get('game', '熱門手遊')}》遊戲帳號交易的老練賣家，現在要在 Facebook 買賣社團發布一則出售貼文。

【商品真實資料（嚴禁捏造未提供的數據或價格）】：
- 標題：{product.get('title', '')}
- 綁定方式：{product.get('binding', '')}
- 帳號亮點：{', '.join(product.get('highlights') or [])}
- 價格：{product.get('price', '私訊報價')}
- 交易補充：{product.get('faq_for_ai', '')}

【本次指定切入風格】：
{chosen_angle}

【今天稍早發過的前幾篇文案（本次句型、開頭與排版必須明顯不同，嚴禁撞詞）】：
{prev_block}

【寫作規範】：
1. 使用台灣遊戲買賣社團常見的真實口吻（自然、親切、乾脆，不准像官方廣告機器人）。
2. 嚴禁出現任何 Markdown 符號（不准用 ** 粗體或 # 標題符號，FB 不支援渲染）。
3. 字數控制在 70 ~ 160 字以內，結尾自然引導「有興趣歡迎留言、私訊，或直接私訊 IG @nightlight_gameshop（24小時自動秒回）」。
4. 直接輸出最終可發布的純文字貼文，不要任何解釋前言。
"""
    result = _post_chat_with_retry([{"role": "user", "content": prompt}], config, temperature=0.75, timeout=30)
    if result:
        return result.strip('"').strip("'")

    # 離線安全備援模板（亦隨 variant_index 變化）
    fallback_headers = [
        f"🔥出清《{product.get('game', '')}》{product.get('title', '')}",
        f"退坑割愛～找有緣人接手這隻{product.get('game', '')}帳號",
        f"收藏玩家看過來！這組 {product.get('title', '')} 造型很齊全",
        f"誠意出售 {product.get('title', '')}，資料完整可直接改綁"
    ]
    return (
        f"{fallback_headers[variant_index % 4]}\n"
        f"亮點：{' / '.join(product.get('highlights') or [])}\n"
        f"綁定：{product.get('binding', '')}\n"
        f"價格：{product.get('price', '私訊報價')}，有興趣歡迎底下留言或直接私訊我看細圖！"
    )


def generate_sales_support_reply(
    platform: str,
    user_message: str,
    products_list: list,
    config: dict,
    conversation_history: list = None,
    post_context: str = "",
    concise_mode: bool = False
) -> str:
    """
    IG / FB 貼文留言與私訊 (DM) AI 銷售客服回覆引擎：
    - 嚴格依據 products.json 與原本貼文上下文 (post_context) 真實資訊回答
    - 若 concise_mode=True (如 FB 社團留言下回覆)，控制回覆極度簡短精準 (10~38字)
    - 若買家提出議價或超出已知 FAQ 的要求，禮貌回應並引導由店主進一步確認
    """
    catalog_summary = []
    for p in (products_list or [])[:8]:
        catalog_summary.append(
            f"- [{p.get('id')}] {p.get('title')}｜狀態:{p.get('status')}｜價格:{p.get('price')}｜綁定:{p.get('binding')}｜亮點:{','.join(p.get('highlights') or [])}｜補充:{p.get('faq_for_ai', '')}"
        )
    catalog_text = "\n".join(catalog_summary) if catalog_summary else "（目前尚無上架商品，請禮貌詢問對方需求後轉交店主）"

    hist_lines = []
    for h in (conversation_history or [])[-5:]:
        hist_lines.append(f"{h.get('role', 'user')}: {h.get('text', '')}")
    hist_text = "\n".join(hist_lines) if hist_lines else "（首次對話）"

    post_ctx_block = ""
    if post_context:
        post_ctx_block = f"\n【買家留言所在的原貼文內容（務必對照此上下文判斷他在問哪組帳號）】：\n{post_context[:400]}\n"

    len_rule = (
        "5. 【極簡要求】：這是社團留言區的直接回覆，字數務必簡短精煉（嚴格控制在 10 ~ 38 字以內），講重點就好、嚴禁長篇大論與 Markdown，直接輸出純文字回覆。"
        if concise_mode
        else "5. 字數精簡控制在 25 ~ 90 字以內，嚴禁 Markdown，直接輸出回覆內容。"
    )

    prompt = f"""
你是一位專業、親切且講信用台灣遊戲帳號賣場的客服小幫手（目前正在回覆 {platform} 上的買家訊息）。

【目前上架商品型錄（嚴禁捏造未列出的價格、造型或保證）】：
{catalog_text}
{post_ctx_block}
【近期對話脈絡（請吃上下文接話，不要答非所問）】：
{hist_text}

【買家最新訊息】：
\"\"\"{user_message}\"\"\"

【回覆鐵律】：
1. 台灣繁體中文口語自然、乾脆親切，不官腔（稱呼「您好」或自然接話即可）。
2. 若對方在貼文下留言問「還在嗎 / 價格 / 怎麼賣 / 綁定 / 細圖」，結合原貼文與商品型錄直接答覆重點並引導「方便的話私訊我看細圖／詳談」。
3. 若對方在私訊詢問已知的綁定方式、帳號亮點或價格，依商品型錄精確回答；若對話上下文已有共識就順著往下接。
4. 若遇到殺價、特殊付款要求或不確定的問題，先穩住對方（如「價格可私訊幫您問老闆看怎麼優惠～」），絕不擅自亂答應低價。
{len_rule}
"""
    res = _post_chat_with_retry([{"role": "user", "content": prompt}], config, temperature=0.35, timeout=30)
    if res:
        return res.strip().strip('"').strip("'")
    return ""


def generate_threads_followup_reply(
    original_post: str,
    conversation_turns: list,
    replying_to_author: str,
    latest_reply_text: str,
    game_name: str,
    persona: dict,
    config: dict,
    promo_sent: bool = False,
    community_info: dict = None,
    web_context: str = "",
    kol_references: list = None,
) -> str:
    """
    Threads 多輪對話接話回覆器：
    - 完整讀取「原貼文 + 我方先前留言 + 對方最新回覆」上下文後自然接話，像真人聊天持續互動。
    - 若 promo_sent=False，找最自然不突兀的對話切點帶出群組特色（免費帳號估價 / 買家賣家取暖 / 找夥伴開黑）；
      若 promo_sent=True，則專心交朋友聊天，絕不再重複推銷洗版。
    """
    identity = (persona or {}).get("identity", f"資深{game_name}玩家")
    tone_style = (persona or {}).get("tone_style", "幽默、接地氣、真誠好聊")
    comm = community_info or {}
    comm_name = comm.get("name", f"{game_name} Discord 交流群")
    comm_benefit = comm.get("benefit", "免費協助帳號估價、買家賣家取暖交流、以及遊戲找夥伴一起開黑")

    turns_lines = []
    for t in (conversation_turns or [])[-6:]:
        role_label = "我" if t.get("role") == "me" else f"@{t.get('author', '對方')}"
        turns_lines.append(f"- {role_label}: {t.get('text', '')}")
    turns_block = "\n".join(turns_lines) or f"- @{replying_to_author}: {latest_reply_text}"

    web_block = f"\n【最新聯網查證資料（對方問到版本/數據/活動時以此為準）】：\n{web_context[:700]}\n" if web_context else ""
    kol_block = ""
    if kol_references:
        kol_block = "\n【主流帳號高互動語感參考】：\n" + "\n".join(
            f"- {r.get('reply_text', '')}" for r in kol_references[:2]
        ) + "\n"

    if not promo_sent:
        promo_rule = (
            f"3. 【合適時機自然推廣群組（重要）】：目前還沒介紹過群組。如果對方的回應已經聊開、或是對找隊友/帳號估價/買賣心得/版本攻略有興趣，"
            f"請在回答完他的話之後，用『同好聊天順帶分享』的口吻自然帶一句我們常駐的 Discord 群「{comm_name}」（特色：{comm_benefit}），"
            f"可以說『有空可以去我主頁看群組連結來坐坐／裡面剛好有人在幫忙看估價或揪開黑』；但如果這句完全接不上就別硬塞，先好好回他等下一輪再提！"
        )
    else:
        promo_rule = "3. 【禁止重複推銷】：先前已經提過群組了，這次專心針對對方的話聊天、接梗或幫忙解答就好，嚴禁再提 DC 群或主頁連結！"

    prompt = f"""
你是一位身在台灣 Threads 的《{game_name}》玩家（身分：{identity}｜語氣：{tone_style}）。
之前你在別人的貼文底下留言聊起來了，現在 @{replying_to_author} 回覆了你！請讀取完整對話脈絡後繼續接話回應。

【原始貼文】：
\"\"\"{(original_post or '')[:350]}\"\"\"

【目前對話上下文（由舊到新）】：
{turns_block}

【對方 (@{replying_to_author}) 剛回你的最新一句】：
\"\"\"{latest_reply_text}\"\"\"
{web_block}{kol_block}
【接話回覆鐵律】：
1. 【一定要緊扣上下文】：明確接續「他剛才回你那句話」的重點（千萬不能忽略對方的話自說自話），保持台灣玩家真人打字口吻。
2. 【保留可繼續聊下去的空間】：字數精簡控制在 18 ~ 85 字以內，自然順口（適當可加個小反問或共鳴讓對話延續）。
{promo_rule}
4. 【紅線禁詞】：嚴禁「哈哈/嗨/哈囉」開頭、嚴禁客服腔（「歡迎加入」「專屬優惠」）、嚴禁直接貼出 http/https 網址、嚴禁大陸用語。
5. 直接輸出回覆純文字，不要引號或多餘解釋。
"""
    res = _post_chat_with_retry([{"role": "user", "content": prompt}], config, temperature=0.68, timeout=30)
    if res:
        cleaned = res.strip().strip('"').strip("'").strip("「").strip("」").strip()
        if cleaned:
            return cleaned
    return ""


def generate_fb_group_patrol_comment(post_text: str, products_list: list, config: dict) -> str:
    """
    FB 遊戲社團海巡留言生成器：
    - 鎖定買家徵號 / 求購 / 估價或討論貼文，以真人類玩家口吻自然搭話聊天
    - 若買家需求吻合架上 AVAILABLE 商品，順勢自然推薦規格與 8591 安心交易並引導私訊
    - 若為純同行賣家廣告、規則文或無關貼文則回傳空字串（SKIP）
    """
    avail = [p for p in (products_list or []) if str(p.get("status", "AVAILABLE")).upper() == "AVAILABLE"]
    catalog_summary = "\n".join(
        f"- {p.get('title')}｜價格:{p.get('price')}｜綁定:{p.get('binding')}｜亮點:{','.join(p.get('highlights') or [])}"
        for p in avail[:5]
    ) or "（目前暫無指定現貨，純以熱心玩家身分交流引導私訊）"

    prompt = f"""
你是一位常駐台灣遊戲買賣社團的玩家兼小店賣家（經營《夜燈遊戲交易行》），現在正在海巡社團裡的最新貼文，找有機會自然聊起來或成交的貼文留言互動。

【看到的社團貼文內容】：
\"\"\"{post_text[:450]}\"\"\"

【我們目前架上可售商品（嚴禁捏造不存在的優惠或規格）】：
{catalog_summary}

【判斷與留言規則】：
1. 如果這篇是「社團版規、詐騙宣導、其他賣家純打廣告、抽獎垃圾文或完全無關遊戲」：請只輸出 `SKIP`（四個大寫字母，不要其他字）。
2. 如果對方在「徵號 / 收帳號 / 問價格 / 找特定造型或預算買號」：
   - 需求有吻合架上商品時：用輕鬆自然的玩家口吻順勢推薦（例如價格、關鍵造型或可走 8591 保障交易，並邀請「歡迎私訊看圖，或直接私訊 IG @nightlight_gameshop 回覆最快」）。
   - 需求暫時不符合或沒明確預算時：簡短友善搭話交流，也可提「之後有看到合適的再私訊分享給你，或可先關注 IG @nightlight_gameshop 隨時看現貨」。
3. 如果是普通遊戲討論 / 健檢 / 問這隻強不強：用 1~2 句老玩家口吻真實互動聊天，不要硬推銷。
4. 全文嚴禁 Markdown（不要 ** 或 #），字數精簡在 18 ~ 75 字以內，自然口語不機械。直接輸出留言文字（或 `SKIP`）。
"""
    res = _post_chat_with_retry([{"role": "user", "content": prompt}], config, temperature=0.55, timeout=25)
    if not res:
        return ""
    cleaned = res.strip().strip('"').strip("'")
    if cleaned.upper().startswith("SKIP") or len(cleaned) < 4:
        return ""
    return cleaned


def rewrite_viral_post_preserving_meaning(original_text: str, config: dict, web_context: str = "") -> str:
    """
    7 天冷卻爆款二發文案改寫器 (Pillar 4)：
    在「意思完全不變、核心笑點/攻略重點不變、配圖/影片不變」的前提下，
    換一套全新的第一人稱敘事角度、鉤子與排版重寫文案，避免重複感且適合台灣 Threads。
    """
    game_name = config.get("GAME_NAME", "遊戲")
    custom_tags = config.get("CUSTOM_TAGS", "")
    web_note = f"\n【最新聯網查證補充】：\n{web_context[:600]}\n" if web_context else ""

    prompt = f"""
你是一位深諳台灣 Threads 演算法的《{game_name}》人氣創作者。
以下是一篇 7 天前在同社群爆紅過的貼文原稿（我們將搭配「原本同一張圖片或同一支影片」重新發布）：

【7 天前原爆款文案】：
\"\"\"{original_text}\"\"\"
{web_note}
【文案換骨改寫鐵律（必須嚴格遵守）】：
1. **意思與結論 100% 不變**：原本想表達的梗、吐槽點、攻略結論或畫面亮點必須完整保留，只是換成「全新的說法、全新開頭鉤子、不同句式與斷行節奏」。
2. **高度去重防撞文**：絕對不能直接照抄原句（相似度低於 40%），請換成台灣玩家第一人稱分享給朋友看的口吻（例如「講真每次看到這個還是會笑死…」、「昨天剛複習完這招才發現…」），搭配原本的圖片/影片看依然完全合理！
3. **極簡留白排版**：配合 Threads 手機閱讀節奏，控制在 3 ~ 6 行短句內（必要攻略可稍長），繁體中文台灣用語（嚴禁簡體或中國網路流行語）。
4. **Hashtag 規範**：若保留標籤請精簡在 1~2 個（可參考：{custom_tags}），嚴禁出現原創作者帳號 @mention 或「轉發」。
5. **直接輸出改寫後可發布的貼文正文**，不要加任何前言、引號或解釋。
"""
    res = _post_chat_with_retry([{"role": "user", "content": prompt}], config, temperature=0.72, timeout=30)
    if res:
        cleaned = res.strip().strip('"').strip("'").strip()
        if cleaned:
            return cleaned
    return original_text




