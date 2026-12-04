import os
import sys
import json
import random
import requests
import datetime
from typing import Dict, Any, List, Optional

import account_manager

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ==============================================================================
# 🧠 模組一：意圖識別與客戶資格審查器 (Intent Qualification Filter)
# 架構借鑑：kaymen99/sales-outreach-automation-langgraph
# ==============================================================================

def evaluate_lead_intent(post_text: str, game_name: str, config: dict) -> dict:
    """
    對目標社群貼文進行深度意圖分析 (打分 1~5 分)：
    - 5分：極高意圖（明確尋求建議、卡關求救、尋找隊友、問裝備怎麼配）
    - 4分：高意圖（抱怨野團坐牢、抱怨自己打不過、新手剛入坑迷茫）
    - 3分：泛泛討論／心得分享（無推銷切入點）
    - 1~2分：純發洩抱怨、辱罵遊戲、官方新聞、純無意義曬圖（直接跳過）
    """
    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")

    prompt = f"""
你是一位深諳社群心理學的「AI 客戶意圖分析專家」。
請分析以下這篇在 Threads 上的【{game_name}】玩家貼文：

\"\"\"{post_text}\"\"\"

【任務評估指標】：
1. **第一道絕對關卡**：這篇貼文**是否真的是在討論【{game_name}】相關話題**？如果它是在講完全不相關的其他遊戲、日常廣告或無關話題，必須直接判定 `is_target_game: false`、`intent_score: 1`、`should_reply: false`！
2. 該玩家是否具有「求助、卡關／卡排位、找人一起玩、問出裝奧義、想估算或討論遊戲帳號價值、對野團或環境感到無奈」等明確聊天／互動痛點？
3. 我們是否有自然切入「幫忙解答／聊天 ＋ 順勢介紹專屬社群（組隊開黑、帳號估價、商人交流取暖）」的空間？

【打分維度 (1 ~ 5 分)】：
- 5分：明確在聊【{game_name}】且強烈求助、徵玩伴、問出裝攻略或問帳號估價/交易交流
- 4分：明確在聊【{game_name}】且帶有情緒痛點吐槽（例如「單排又遇到演員」、「連敗心好累」、「找不到人雙排」、「這造型值得抽嗎」）
- 3分：普通【{game_name}】遊戲日常、情報或趣味討論（適合交朋友聊天）
- 1~2分：非目標遊戲、純謾罵、政治、無關垃圾文

【回傳格式要求（必須且僅能以 JSON 回傳）】：
{{
  "is_target_game": true或false,
  "intent_score": 1到5的整數,
  "intent_category": "SEEKING_ADVICE | LOOKING_FOR_GROUP | GAMEPLAY_STRUGGLE | CASUAL_CHAT | IRRELEVANT",
  "pain_point": "原PO的核心痛點或困擾（15字以內，若無則填無）",
  "should_reply": true若(is_target_game為true且score>=4)否則false,
  "reason": "簡述判定理由 (20字以內)"
}}
"""
    import time
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    for attempt in range(2):
        try:
            res = requests.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={
                    "model": primary_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2
                },
                timeout=25
            )
            if res.status_code == 200:
                c = res.json()["choices"][0]["message"]["content"]
                import re
                m = re.search(r"\{.*\}", c, re.DOTALL)
                if m:
                    parsed = json.loads(m.group(0))
                    if parsed.get("is_target_game") is False:
                        parsed["intent_score"] = 1
                        parsed["should_reply"] = False
                    return parsed
        except Exception as e:
            print(f"⚠️ [Intent Evaluator] 第 {attempt+1} 次意圖評估異常: {e}")
            if attempt == 0:
                time.sleep(2)

    # Fallback default: do NOT force reply when API fails
    return {
        "is_target_game": False,
        "intent_score": 1,
        "intent_category": "IRRELEVANT",
        "pain_point": "無",
        "should_reply": False,
        "reason": "評估連線失敗安全跳過"
    }

# ==============================================================================
# 🥷 模組二：變色龍隱形推銷生成器 (Chameleon Stealth Generator)
# 架構借鑑：AICMO/AiCMO-Marketing-Prompt-Collection
# 採用黃金 80/20 刺客原則：80% 專業硬核解法 ＋ 20% 第三方無辜分享
# ==============================================================================

def generate_stealth_chameleon_reply(
    post_text: str,
    author: str,
    pain_point: str,
    game_name: str,
    config: dict,
    product_context: dict = None,
    web_context: str = "",
    kol_references: list = None
) -> str:
    """
    生成高情商、高專業度、零廣告感的變色龍回覆：
    - 前 80%：針對對方具體痛點，結合最新聯網事實與主流 KOL 討論神回覆，給出真正有用且好聊的實戰建議。
    - 後 20%：以「我也是受害者，後來跟語音群獵友一起開荒」的第三方視角自然帶出 Discord 社群邀請。
    - 嚴格禁止所有行銷號詞彙與生硬網址！
    """
    base_url = (os.getenv("AI_BASE_URL") or config.get("AI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
    api_key = os.getenv("AI_API_KEY") or config.get("AI_API_KEY", "")
    primary_model = config.get("AI_MODEL", "gemini-3.5-flash-lite")

    if not product_context:
        product_context = {
            "name": f"{game_name} Discord 交流群",
            "benefit": "找人一起開黑打排位、協助帳號估價、以及同好／商人交流取暖",
            "access_method": "個人主頁 Bio 有專屬進群連結"
        }

    prod_name = product_context.get("name", f"{game_name} 交流群")
    prod_benefit = product_context.get("benefit", "找人一起玩、協助帳號估價與交流取暖")

    kol_block = ""
    if kol_references:
        ref_lines = [f"- [{r.get('source_kol', '@KOL')}] 「{r.get('reply_text', '')}」" for r in kol_references[:3]]
        kol_block = f"\n【主流 Threads 帳號近期相似討論神回覆參考（可參考語氣或直接化用）】：\n" + "\n".join(ref_lines) + "\n"

    web_block = ""
    if web_context:
        web_block = f"\n【最新聯網查證資料（務必以真實最新情報回答，不要瞎猜）】：\n{web_context[:800]}\n"

    prompt = f"""
你是一位身在台灣 Threads 的資深【{game_name}】玩家。
你看見了玩家 @{author} 發布的這篇最新貼文：
\"\"\"{post_text}\"\"\"

【已偵測核心痛點/聊天切入點】：{pain_point}
【我們的軟性推廣社群】：{prod_name}（特色：{prod_benefit}）
{kol_block}{web_block}
【AICMO 變色龍隱形推銷四大鐵律（嚴格執行）】：
1. 【80% 扎實專業解答與真實聊天感（建立絕對信任）】：
   - 開頭先像真實朋友一樣接話聊天，並針對對方提到的英雄、版本、出裝、排位狀況、造型或帳號估價疑問給予具體中肯的建議（優先採用上方最新聯網資料與 KOL 討論共識）。
2. 【20% 見縫插針自然推薦社群】：
   - 絕不能像客服或行銷號，不要每次都套用同一句制式話術。
   - 僅在聊天非常契合時（例如找人雙排開黑、問帳號行情／估價、討論買賣或單排孤單），輕描淡寫提一句「平常我都跟我加的那個 DC 群友一起排或互相幫忙看帳號行情，主頁有放連結有空可以來坐坐」之類自然分享（若話題單純聊天就不硬推群組）。
3. 【紅線禁詞庫（違者死罪）】：
   - 嚴禁出現：「歡迎加入」、「推薦大家」、「官方」、「專屬優惠」、「點此連結」。
   - 嚴禁放任何 raw URL 網址（Threads 留言放連結容易被降權或判定垃圾訊息）。
4. 【語氣與長度】：
   - 台灣道地玩家口吻，口語自然、好接話、不說教、無機器人腔。
   - 總長度嚴格控制在 40 ~ 100 個字以內！

【輸出要求】：直接輸出最終回覆內容，不要任何多餘引號或前言。
"""
    import ai_engine
    c = ai_engine._post_chat_with_retry(
        [{"role": "user", "content": prompt}],
        config,
        temperature=0.65,
        timeout=35,
    )
    if c:
        c = c.strip().strip('"').strip("'").strip("「").strip("」").strip()
        if c:
            return c
    return ""

# ==============================================================================
# 📊 模組三：推銷潛在客戶追蹤器 (Lead Tracker)
# ==============================================================================

def get_leads_file(acc_id: str) -> str:
    acc_dir = os.path.join(BASE_DIR, "accounts", acc_id)
    os.makedirs(acc_dir, exist_ok=True)
    return os.path.join(acc_dir, "sales_leads.json")

def log_sales_lead(acc_id: str, lead_data: dict):
    fpath = get_leads_file(acc_id)
    leads = []
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                leads = json.load(f)
        except Exception:
            pass
    lead_data["id"] = f"lead_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}_{random.randint(100, 999)}"
    lead_data["created_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    leads.append(lead_data)
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(leads, f, indent=2, ensure_ascii=False)
    print(f"📌 [Sales Lead] 已登記潛在客戶追蹤：@{lead_data.get('author')} (Intent: {lead_data.get('intent_score')}分)")
