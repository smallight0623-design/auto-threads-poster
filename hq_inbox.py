"""
統一客服與三平台互動收件匣 + 異常轉接老闆警報 (借鑑 Chatwoot)
將 Instagram (留言/DM)、Facebook (社團留言/個人DM)、Threads (海巡多輪對話)
彙總成統一工作台數據，並在偵測到議價或需人工確認時即時推送 Discord 警報。
"""

import json
import os
from typing import Any, Dict, List

import proxy_browser

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

HANDOFF_KEYWORDS = [
    "便宜", "殺價", "最低", "算多少", "刀", "議價", "分期", "面交", "匯款",
    "8591", "實收", "手續費", "老闆", "加賴", "line", "dc談", "私訊談"
]


def _load_json(path: str, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def should_escalate_to_owner(buyer_text: str, ai_reply: str = "") -> bool:
    """判斷買家訊息是否涉及殺價、特殊付款或需老闆人工接手"""
    b_low = (buyer_text or "").lower()
    r_low = (ai_reply or "").lower()
    if any(k in b_low for k in HANDOFF_KEYWORDS):
        return True
    if any(k in r_low for k in ("問老闆", "確認後", "老闆進一步")):
        return True
    return False


def notify_owner_handoff(platform: str, buyer_label: str, buyer_text: str, ai_reply: str) -> bool:
    """當需要老闆接手談價或確認細節時，立即推播 Discord 通知"""
    if not should_escalate_to_owner(buyer_text, ai_reply):
        return False
    return proxy_browser.send_discord_alert(
        f"🛎️ 客戶待老闆接手通知（{platform}）",
        (
            f"**對象**：{buyer_label}\n"
            f"**對方訊息**：{buyer_text[:280]}\n"
            f"**AI 暫時先回**：{ai_reply[:280]}\n\n"
            f"💡 請查看總部網站「統一客服收件匣」或直接前往該平台接手成交！"
        ),
        color=0xF59E0B,
        footer_text="HQ Chatwoot-Style 客服人工轉接警報",
    )


def collect_unified_inbox(limit_per_source: int = 25) -> List[Dict[str, Any]]:
    """彙總 IG / FB / Threads 三大平台的最新互動與客服訊息"""
    items: List[Dict[str, Any]] = []

    # 1. Instagram 留言與私訊
    ig_cmts = _load_json(os.path.join(BASE_DIR, "accounts", "acc_ig_store", "ig_replied_comments.json"), {})
    for cid, c in list(ig_cmts.items())[-limit_per_source:]:
        if not isinstance(c, dict):
            continue
        user_txt = c.get("user_text", "")
        rep_txt = c.get("reply_text", "")
        items.append({
            "id": f"ig_cmt_{cid}",
            "platform": "Instagram 留言",
            "platform_key": "ig",
            "customer": "IG 貼文買家",
            "customer_text": user_txt,
            "bot_reply": rep_txt,
            "tag": "議價待確認" if should_escalate_to_owner(user_txt, rep_txt) else "已回覆",
            "needs_handoff": should_escalate_to_owner(user_txt, rep_txt),
            "timestamp": c.get("replied_at", ""),
            "url": "",
        })

    ig_dms = _load_json(os.path.join(BASE_DIR, "accounts", "acc_ig_store", "ig_dm_history.json"), {})
    for conv_id, turns in list((ig_dms.get("threads") or {}).items())[-limit_per_source:]:
        if not turns:
            continue
        last_buyer = next((t.get("text", "") for t in reversed(turns) if t.get("role") == "buyer"), "")
        last_seller = next((t.get("text", "") for t in reversed(turns) if t.get("role") == "seller"), "")
        items.append({
            "id": f"ig_dm_{conv_id}",
            "platform": "Instagram 私訊",
            "platform_key": "ig",
            "customer": f"DM 對話 {str(conv_id)[-6:]}",
            "customer_text": last_buyer,
            "bot_reply": last_seller,
            "tag": "議價待確認" if should_escalate_to_owner(last_buyer, last_seller) else f"私訊({len(turns)//2}輪)",
            "needs_handoff": should_escalate_to_owner(last_buyer, last_seller),
            "timestamp": "",
            "url": "",
        })

    # 2. Facebook 社團留言與個人私訊
    fb_cmts = _load_json(os.path.join(BASE_DIR, "accounts", "acc_fb_groups", "fb_replied_comments.json"), {})
    for cid, c in list(fb_cmts.items())[-limit_per_source:]:
        if not isinstance(c, dict):
            continue
        user_txt = c.get("user_text", "")
        rep_txt = c.get("reply_text", "")
        items.append({
            "id": f"fb_cmt_{cid}",
            "platform": "Facebook 社團留言",
            "platform_key": "fb",
            "customer": "FB 社團買家",
            "customer_text": user_txt,
            "bot_reply": rep_txt,
            "tag": "議價待確認" if should_escalate_to_owner(user_txt, rep_txt) else "已留言下簡回",
            "needs_handoff": should_escalate_to_owner(user_txt, rep_txt),
            "timestamp": c.get("at", ""),
            "url": c.get("permalink", ""),
        })

    fb_dms = _load_json(os.path.join(BASE_DIR, "accounts", "acc_fb_groups", "fb_personal_dm_history.json"), {})
    for href, turns in list((fb_dms.get("threads") or {}).items())[-limit_per_source:]:
        if not turns:
            continue
        last_buyer = next((t.get("text", "") for t in reversed(turns) if t.get("role") == "buyer"), "")
        last_seller = next((t.get("text", "") for t in reversed(turns) if t.get("role") == "seller"), "")
        items.append({
            "id": f"fb_dm_{href[-10:]}",
            "platform": "Facebook 私訊",
            "platform_key": "fb",
            "customer": f"FB 買家 {href.split('/')[-1][:10]}",
            "customer_text": last_buyer,
            "bot_reply": last_seller,
            "tag": "議價待確認" if should_escalate_to_owner(last_buyer, last_seller) else "已回覆私訊",
            "needs_handoff": should_escalate_to_owner(last_buyer, last_seller),
            "timestamp": "",
            "url": href if str(href).startswith("http") else f"https://www.facebook.com{href}",
        })

    # 3. Threads 多輪對話追蹤
    th_convs = _load_json(os.path.join(BASE_DIR, "accounts", "acc_primary", "thread_conversations.json"), {})
    for p_url, cv in list(th_convs.items())[-limit_per_source:]:
        turns = cv.get("turns") or []
        last_user = next((t.get("text", "") for t in reversed(turns) if t.get("role") == "user"), cv.get("original_post", ""))
        last_me = next((t.get("text", "") for t in reversed(turns) if t.get("role") == "me"), "")
        items.append({
            "id": f"th_{p_url[-12:]}",
            "platform": "Threads 互動聊群",
            "platform_key": "threads",
            "customer": f"@{cv.get('op_author', 'threads_user')}",
            "customer_text": last_user,
            "bot_reply": last_me,
            "tag": "已推群組" if cv.get("promo_sent") else f"聊天進行中({len(turns)}句)",
            "needs_handoff": False,
            "timestamp": cv.get("updated_at", ""),
            "url": cv.get("post_url", p_url),
        })

    items.sort(key=lambda x: (bool(x.get("needs_handoff")), x.get("timestamp", "")), reverse=True)
    return items
