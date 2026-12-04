import os
import json
import datetime
from typing import List, Dict, Any, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUEUE_FILE = os.path.join(BASE_DIR, "content_queue.json")
POSTED_HISTORY_FILE = os.path.join(BASE_DIR, "posted_ids.json")
MAX_QUEUE_CAPACITY = 200
TTL_DAYS = 7  # 素材保鮮期：超過 7 天未發布之非突發素材自動過期修剪

SLOT_AUDIENCE_PROFILES = {
    "morning": {
        "label": "晨間通勤／摸魚上班族",
        "preferred_media": ("IMAGE", "TEXT"),
        "keywords": ["迷因", "搞笑", "早安", "摸魚", "梗圖", "meme", "funny", "news", "情報", "宣傳"]
    },
    "lunch": {
        "label": "午休配飯看片黨",
        "preferred_media": ("VIDEO", "IMAGE"),
        "keywords": ["精華", "短片", "神操作", "clip", "highlight", "速刷", "武器", "實測"]
    },
    "afternoon": {
        "label": "下午茶研究配裝／二創受眾",
        "preferred_media": ("IMAGE", "VIDEO", "TEXT"),
        "keywords": ["二創", "捏臉", "外觀", "配裝", "技巧", "build", "fashion", "art", "討論"]
    },
    "evening": {
        "label": "下班黃金開荒主力",
        "preferred_media": ("TEXT", "IMAGE", "VIDEO"),
        "keywords": ["攻略", "配裝", "弱點", "教學", "開荒", "活動", "更新", "guide", "meta", "tips", "patch"]
    },
    "night": {
        "label": "深夜夜貓組隊獵人",
        "preferred_media": ("VIDEO", "TEXT", "IMAGE"),
        "keywords": ["貓車", "翻車", "野團", "連線", "語音", "深夜", "fail", "cart", "solo", "co-op"]
    }
}


def taiwan_now() -> datetime.datetime:
    """回傳台灣時區 (UTC+8) 的本地時間物件，確保 GitHub Actions UTC 環境時段判斷準確"""
    tz_tw = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz_tw).replace(tzinfo=None)


def load_posted_history() -> Dict[str, str]:
    """載入已發布貼文歷史紀錄 (ID -> 發布時間)"""
    if not os.path.exists(POSTED_HISTORY_FILE):
        return {}
    try:
        with open(POSTED_HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                # 兼容舊版純 ID 陣列
                return {pid: taiwan_now().strftime("%Y-%m-%d %H:%M:%S") for pid in data}
            return data
    except Exception as e:
        print(f"⚠️ 載入 posted_ids.json 失敗: {e}")
        return {}

def save_posted_history(data: Dict[str, str]):
    with open(POSTED_HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def record_posted_id(post_id: str):
    """將發布完成之貼文 ID 納入歷史黑名單，保留一週防止再次抓取"""
    data = load_posted_history()
    now = taiwan_now()
    data[post_id] = now.strftime("%Y-%m-%d %H:%M:%S")
    # 清理超過 7 天之超時過期 ID
    cleaned = {}
    for pid, t_str in data.items():
        try:
            dt = datetime.datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S")
            if (now - dt).days <= TTL_DAYS:
                cleaned[pid] = t_str
        except Exception:
            cleaned[pid] = t_str
    save_posted_history(cleaned)

def is_already_posted(post_id: str) -> bool:
    """檢查貼文是否在過去一週內已被發布過"""
    data = load_posted_history()
    if post_id not in data:
        return False
    t_str = data[post_id]
    try:
        dt = datetime.datetime.strptime(t_str, "%Y-%m-%d %H:%M:%S")
        return (taiwan_now() - dt).days <= TTL_DAYS
    except Exception:
        return True

def load_queue() -> List[Dict[str, Any]]:
    if not os.path.exists(QUEUE_FILE):
        return []
    try:
        with open(QUEUE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"⚠️ 載入 content_queue.json 失敗: {e}")
        return []

def save_queue(queue: List[Dict[str, Any]]):
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue, f, ensure_ascii=False, indent=2)

def determine_timeslot_buckets(post: Dict[str, Any]) -> List[str]:
    """
    依據貼文調性、內容類型與媒體形式，動態劃分最適合發布的黃金時段標籤：
    - morning: 晨間通勤 (08:45, 10:30) - 輕鬆短圖、早晨迷因、日常問候
    - lunch: 午休小憩 (12:15, 14:00) - 實用速食乾貨、趣味神操作、高光短影音
    - afternoon: 午後休閒 (16:00, 18:00) - 二創美術繪圖、趣聞、社群話題
    - evening: 晚間黃金主力開荒 (19:45, 21:15) - 深度配裝、怪物打法攻略、硬核機制、重大版本更新
    - night: 深夜夜貓 (22:45, 23:59) - 貓車自嘲、同溫層夜聊、極限精彩高光
    """
    title = post.get("title", "").lower()
    content = post.get("full_content", "").lower()
    media_type = post.get("media_type", "TEXT")
    is_guide = post.get("is_priority_guide", False)

    # 突發重大情報 / 官方公告 -> 標註 instant，全時段皆可發且享有最高優先級
    breaking_kws = ["官方公告", "維修公告", "緊急維護", "宣傳片", "official trailer", "最新預告", "release date", "正式發售日"]
    if any(kw in title for kw in breaking_kws):
        return ["instant", "morning", "lunch", "afternoon", "evening", "night"]

    buckets = set()
    if is_guide:
        # 攻略乾貨：最適合晚上黃金開荒檔與午休充能檔
        buckets.add("evening")
        buckets.add("lunch")

    if media_type == "VIDEO":
        # 短影音高光：午間、午後摸魚、深夜
        buckets.update(["lunch", "afternoon", "night"])
    elif media_type == "IMAGE":
        # 圖文二創與迷因：晨間通勤、午後放鬆、深夜共鳴
        buckets.update(["morning", "afternoon", "night"])
    else:
        # 純文字討論與心得：午後茶餘飯後、晚間深度開荒、深夜閒聊
        buckets.update(["afternoon", "evening", "night"])

    if not buckets:
        buckets.add("general")
    return sorted(list(buckets))

def compute_audience_fit_score(post: Dict[str, Any], audience_profile: Optional[Dict[str, Any]] = None) -> tuple:
    """
    針對蓄水池 (Reservoir) 計算每篇素材對目標受眾的匹配分數 (0~100)、推薦原因與最適黃金時段：
    - 頭部帳號精選來源 / 7天冷卻成熟爆文給予權重加成
    - 圖文/影音呈現、互動熱度、攻略實用價值與時段受眾關鍵字共振加分
    """
    score = 20
    reasons = []
    title = (post.get("title") or "").lower()
    content = (post.get("full_content") or "").lower()
    combined = f"{title} {content}"
    media_type = post.get("media_type", "TEXT")
    has_media = media_type in ("IMAGE", "VIDEO") and (bool(post.get("media_url")) or bool(post.get("local_media_path")))
    upvotes = int(post.get("upvotes") or 0)

    if post.get("is_curated_source"):
        score += 18
        reasons.append(f"指定頭部帳號({post.get('author_handle') or post.get('source_platform', '')})")
    if post.get("is_vault_repost"):
        score += 16
        reasons.append("7天冷卻爆款二發")

    if media_type == "VIDEO" and has_media:
        score += 15
        reasons.append("動態影音吸睛")
    elif media_type == "IMAGE" and has_media:
        score += 12
        reasons.append("圖文視覺豐富")
    elif len(content) >= 60:
        score += 7

    if upvotes >= 1000:
        score += 22
        reasons.append("超高熱度爆款")
    elif upvotes >= 300:
        score += 16
    elif upvotes >= 100:
        score += 11
    elif upvotes >= 30:
        score += 6

    if post.get("is_priority_guide"):
        score += 18
        reasons.append("高實用攻略乾貨")

    # 依據時段受眾檔案交叉評分與補強推薦時段
    matched_slots = set(determine_timeslot_buckets(post))
    for slot_key, prof in SLOT_AUDIENCE_PROFILES.items():
        kw_hits = sum(1 for kw in prof["keywords"] if kw in combined)
        if kw_hits >= 1:
            matched_slots.add(slot_key)
            if kw_hits >= 2:
                score += 6

    if audience_profile:
        pref_kws = [str(k).strip().lower() for k in (audience_profile.get("preferred_topics") or []) if k]
        pref_hits = sum(1 for kw in pref_kws if kw in combined)
        if pref_hits:
            score += min(15, pref_hits * 5)
            reasons.append("高度符合受眾偏好")

    final_score = min(100, score)
    reason_str = " + ".join(reasons[:3]) if reasons else "蓄水池常規受眾匹配"
    return final_score, reason_str, sorted(list(matched_slots))


def get_current_slot_name(dt: Optional[datetime.datetime] = None) -> str:
    """將當前時間映射至 5 大目標黃金時段名稱 (強制台灣 UTC+8)"""
    if dt is None:
        dt = taiwan_now()
    val = dt.hour * 60 + dt.minute

    if 6 * 60 <= val < 11 * 60 + 30:
        return "morning"       # 06:00 ~ 11:30 (覆蓋 08:45, 10:30)
    elif 11 * 60 + 30 <= val < 15 * 60:
        return "lunch"         # 11:30 ~ 15:00 (覆蓋 12:15, 14:00)
    elif 15 * 60 <= val < 18 * 60 + 45:
        return "afternoon"     # 15:00 ~ 18:45 (覆蓋 16:00, 18:00)
    elif 18 * 60 + 45 <= val < 22 * 60:
        return "evening"       # 18:45 ~ 22:00 (覆蓋 19:45, 21:15)
    else:
        return "night"         # 22:00 ~ 05:59 (覆蓋 22:45, 23:59)

def prune_expired_posts(queue: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """清理素材庫中超過 TTL 保鮮期 (7天) 且未被發布的老化素材"""
    now = taiwan_now()
    valid_queue = []
    for item in queue:
        enqueued_time_str = item.get("enqueued_at")
        if enqueued_time_str and not item.get("is_vault_repost"):
            try:
                enq_dt = datetime.datetime.strptime(enqueued_time_str, "%Y-%m-%d %H:%M:%S")
                if (now - enq_dt).days > TTL_DAYS:
                    continue  # 老化過期剔除
            except Exception:
                pass
        valid_queue.append(item)
    return valid_queue

def enqueue_candidates(candidates: List[Dict[str, Any]], history_ids: set, audience_profile: Optional[Dict[str, Any]] = None) -> int:
    """
    將通過規則庫審查的優質素材加入素材儲備庫 (蓄水池 Buffer Queue)
    自動去重、計算受眾匹配度、分發黃金時段標籤、依受眾分數與熱度排序，並控制在 200 篇容量上限內防爆
    """
    queue = load_queue()
    queue = prune_expired_posts(queue)
    existing_ids = {item["id"] for item in queue}
    added_count = 0

    for post in candidates:
        p_id = post.get("id")
        if not p_id or p_id in history_ids or p_id in existing_ids or is_already_posted(p_id):
            continue

        audience_score, audience_reason, timeslot_buckets = compute_audience_fit_score(post, audience_profile)
        is_instant = "instant" in timeslot_buckets

        entry = {
            "id": p_id,
            "title": post.get("title", ""),
            "full_content": post.get("full_content", ""),
            "prewritten_text": post.get("prewritten_text", ""),
            "source_platform": post.get("source_platform", "未知"),
            "author_handle": post.get("author_handle", ""),
            "is_curated_source": bool(post.get("is_curated_source", False)),
            "is_vault_repost": bool(post.get("is_vault_repost", False)),
            "vault_id": post.get("vault_id", ""),
            "media_type": post.get("media_type", "TEXT"),
            "media_url": post.get("media_url"),
            "local_media_path": post.get("local_media_path"),
            "upvotes": post.get("upvotes", 0),
            "replies_count": post.get("replies_count", 0),
            "is_priority_guide": post.get("is_priority_guide", False),
            "priority_reason": post.get("priority_reason", ""),
            "audience_score": post.get("audience_score", audience_score),
            "audience_fit_reason": post.get("audience_fit_reason", audience_reason),
            "instant_priority": is_instant,
            "timeslot_buckets": timeslot_buckets,
            "enqueued_at": taiwan_now().strftime("%Y-%m-%d %H:%M:%S")
        }
        queue.append(entry)
        existing_ids.add(p_id)
        added_count += 1

    # 排序：突發最高優先 -> 7天成熟爆款 / 高受眾匹配分 -> 圖文影音 -> 攻略乾貨 -> 社群熱度
    queue.sort(
        key=lambda x: (
            x.get("instant_priority", False),
            x.get("is_vault_repost", False),
            x.get("audience_score", 0),
            x.get("media_type") in ("IMAGE", "VIDEO") and (bool(x.get("media_url")) or bool(x.get("local_media_path"))),
            x.get("is_priority_guide", False),
            x.get("upvotes", 0)
        ),
        reverse=True
    )

    if len(queue) > MAX_QUEUE_CAPACITY:
        queue = queue[:MAX_QUEUE_CAPACITY]

    save_queue(queue)
    return added_count

def pop_next_post_for_slot(slot_name: Optional[str] = None, audience_profile: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """
    從蓄水池挑選出最適合當前時段與目標受眾的一篇頂級素材以供發布：
    1. 突發重大情報 (instant_priority) 絕對優先插隊
    2. 優先從匹配當前台灣時段 (slot_name 或 general) 的候選集挑選受眾分數最高者
    3. 【防開天窗降級機制】：若該時段桶子為空，平滑退回全庫最高受眾分數素材，絕不漏發
    """
    queue = load_queue()
    if not queue:
        return None

    if slot_name is None:
        slot_name = get_current_slot_name()

    slot_label = SLOT_AUDIENCE_PROFILES.get(slot_name, {}).get("label", slot_name)

    instant_idx = -1
    for idx, item in enumerate(queue):
        if item.get("instant_priority", False):
            instant_idx = idx
            break

    if instant_idx >= 0:
        chosen = queue.pop(instant_idx)
        save_queue(queue)
        record_posted_id(chosen["id"])
        print(f"🚨 [蓄水池選品] 觸發【突發重大情報插隊】：{chosen.get('title')[:30]}...")
        return chosen

    slot_matches = []
    for idx, item in enumerate(queue):
        buckets = item.get("timeslot_buckets", ["general"])
        if slot_name in buckets or "general" in buckets:
            dyn_score = item.get("audience_score")
            if dyn_score is None:
                dyn_score, _, _ = compute_audience_fit_score(item, audience_profile)
            slot_matches.append((idx, item, dyn_score))

    if slot_matches:
        slot_matches.sort(
            key=lambda x: (
                x[1].get("is_vault_repost", False),
                x[2],
                x[1].get("media_type") in ("IMAGE", "VIDEO") and (bool(x[1].get("media_url")) or bool(x[1].get("local_media_path"))),
                x[1].get("is_priority_guide", False),
                x[1].get("upvotes", 0)
            ),
            reverse=True
        )
        best_idx, chosen, best_score = slot_matches[0]
        queue.pop(best_idx)
        save_queue(queue)
        record_posted_id(chosen["id"])
        print(f"🎯 [蓄水池選品] 匹配時段【{slot_name}｜{slot_label}】(受眾分={best_score})：{chosen.get('title')[:30]}... (👍 {chosen.get('upvotes')})")
        return chosen

    print(f"⚠️ [蓄水池選品] 時段【{slot_name}】無專屬素材，退回全庫最高分素材...")
    chosen = queue.pop(0)
    save_queue(queue)
    record_posted_id(chosen["id"])
    return chosen

def pop_next_post() -> Optional[Dict[str, Any]]:
    """向後相容：依當前時間自動匹配時段挑選"""
    return pop_next_post_for_slot()

def remove_from_queue(post_id: str) -> bool:
    """手動從素材庫中剔除不合適的素材"""
    queue = load_queue()
    orig_len = len(queue)
    queue = [p for p in queue if p.get("id") != post_id]
    if len(queue) != orig_len:
        save_queue(queue)
        return True
    return False

def get_queue_preview() -> List[Dict[str, Any]]:
    return load_queue()
