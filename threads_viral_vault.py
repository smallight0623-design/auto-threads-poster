"""
7-Day Cooldown Viral Threads Vault (Pillar 4)
尋找並收錄 Threads 上針對同主題的高熱度熱門貼文（原文 + 圖片/影片原檔），
強制冷卻 7 天（一週）後，改寫成全新不重複文案（意思不變、圖片/影片不變），再排入發佈。
"""

import datetime
import hashlib
import json
import os
import shutil
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_COOLDOWN_DAYS = 7
MAX_GIT_MEDIA_BYTES = 15 * 1024 * 1024  # 15MB 上限以確保 Git 同步順暢


def _taiwan_now() -> datetime.datetime:
    tz_tw = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz_tw).replace(tzinfo=None)


def get_vault_path(acc_id: str) -> str:
    acc_dir = os.path.join(BASE_DIR, "accounts", acc_id)
    os.makedirs(acc_dir, exist_ok=True)
    return os.path.join(acc_dir, "viral_threads_vault.json")


def get_vault_media_dir(acc_id: str) -> str:
    media_dir = os.path.join(BASE_DIR, "accounts", acc_id, "vault_media")
    os.makedirs(media_dir, exist_ok=True)
    return media_dir


def load_vault(acc_id: str) -> List[Dict[str, Any]]:
    fpath = get_vault_path(acc_id)
    if not os.path.exists(fpath):
        return []
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        print(f"⚠️ [Viral Vault] 載入失敗 ({fpath}): {e}")
        return []


def save_vault(acc_id: str, records: List[Dict[str, Any]]):
    fpath = get_vault_path(acc_id)
    # 最多保留最近 300 筆紀錄，優先保留 cooling / queued 與最新已發項目
    if len(records) > 300:
        active = [r for r in records if r.get("status") in ("cooling", "queued")]
        archived = [r for r in records if r.get("status") not in ("cooling", "queued")]
        records = (archived[-max(0, 300 - len(active)):] + active)[-300:]
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


def _persist_vault_media(acc_id: str, post_id: str, media_type: str, media_url: Optional[str]) -> Optional[str]:
    """立即下載並保存爆款貼文的原始圖片或影片至帳號 vault_media/，防止 CDN 連結過期"""
    if media_type not in ("IMAGE", "VIDEO") or not media_url:
        return None
    try:
        import media_handler
        downloaded = media_handler.download_media(media_type, media_url, f"vault_{post_id}")
        if not downloaded or not os.path.exists(downloaded):
            return None

        size_bytes = os.path.getsize(downloaded)
        if size_bytes <= 0:
            return None

        if size_bytes > MAX_GIT_MEDIA_BYTES:
            print(f"ℹ️ [Viral Vault] 媒體檔案過大 ({size_bytes} bytes > 15MB)，改以遠端 URL 備援記錄")
            return None

        vault_media_dir = get_vault_media_dir(acc_id)
        ext = os.path.splitext(downloaded)[1] or (".mp4" if media_type == "VIDEO" else ".jpg")
        rel_path = os.path.join("accounts", acc_id, "vault_media", f"{post_id}{ext}").replace("\\", "/")
        abs_target = os.path.join(BASE_DIR, rel_path)
        shutil.copy2(downloaded, abs_target)
        return rel_path
    except Exception as e:
        print(f"⚠️ [Viral Vault] 保存原始媒體失敗 ({post_id}): {e}")
        return None


def _text_fingerprint(text: str) -> str:
    norm = "".join((text or "").split()).lower()[:120]
    return hashlib.sha1(norm.encode("utf-8", errors="ignore")).hexdigest()[:16]


def collect_viral_threads_to_vault(
    acc_id: str,
    posts: List[Dict[str, Any]],
    min_likes: int = 80,
    cooldown_days: int = DEFAULT_COOLDOWN_DAYS
) -> int:
    """
    將達熱度門檻的 Threads 熱門貼文收入 7 天冷卻倉庫 (Viral Vault)。
    保留原始文案 + 圖片/影片原檔，等待滿一週後改寫文案原圖/原片重發。
    """
    if not posts:
        return 0

    vault = load_vault(acc_id)
    existing_ids = {r.get("id") for r in vault}
    existing_fps = {r.get("text_fingerprint") for r in vault if r.get("text_fingerprint")}
    now = _taiwan_now()
    repost_after_dt = now + datetime.timedelta(days=int(cooldown_days or DEFAULT_COOLDOWN_DAYS))

    added = 0
    for p in posts:
        upvotes = int(p.get("upvotes") or 0)
        if upvotes < min_likes:
            continue

        orig_text = (p.get("full_content") or p.get("title") or "").strip()
        if len(orig_text) < 12:
            continue

        post_id = str(p.get("id") or f"vault_{_text_fingerprint(orig_text)}")
        fp = _text_fingerprint(orig_text)
        if post_id in existing_ids or fp in existing_fps:
            continue

        media_type = p.get("media_type", "TEXT")
        media_url = p.get("media_url")
        local_media_path = p.get("local_media_path") or _persist_vault_media(acc_id, post_id, media_type, media_url)

        entry = {
            "id": post_id,
            "text_fingerprint": fp,
            "author_handle": p.get("author_handle", ""),
            "permalink": p.get("permalink", ""),
            "title": p.get("title") or orig_text.split("\n")[0][:60],
            "original_text": orig_text,
            "media_type": media_type,
            "media_url": media_url,
            "local_media_path": local_media_path,
            "upvotes": upvotes,
            "cooldown_days": int(cooldown_days or DEFAULT_COOLDOWN_DAYS),
            "collected_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "repost_after": repost_after_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "cooling"
        }
        vault.append(entry)
        existing_ids.add(post_id)
        existing_fps.add(fp)
        added += 1

    if added > 0:
        save_vault(acc_id, vault)
        print(f"🧊 [Viral Vault] 新收錄 {added} 篇 Threads 熱門爆文進 7 天冷卻庫 (預計解鎖: {repost_after_dt.strftime('%Y-%m-%d')})")
    return added


def get_matured_vault_posts(acc_id: str, now: Optional[datetime.datetime] = None, limit: int = 3) -> List[Dict[str, Any]]:
    """取出已滿 7 天冷卻期 (now >= repost_after) 且尚未重發的 Threads 爆款素材"""
    vault = load_vault(acc_id)
    if not vault:
        return []

    check_now = now or _taiwan_now()
    matured = []
    for item in vault:
        if item.get("status") != "cooling":
            continue
        repost_after_str = item.get("repost_after", "")
        if not repost_after_str:
            continue
        try:
            ready_dt = datetime.datetime.strptime(repost_after_str, "%Y-%m-%d %H:%M:%S")
        except Exception:
            continue
        if check_now >= ready_dt:
            matured.append(item)

    matured.sort(key=lambda x: int(x.get("upvotes") or 0), reverse=True)
    return matured[:limit]


def mark_vault_post_status(acc_id: str, vault_id: str, new_status: str) -> bool:
    """更新 Vault 貼文狀態 (cooling -> queued -> reposted)"""
    vault = load_vault(acc_id)
    changed = False
    for item in vault:
        if item.get("id") == vault_id:
            item["status"] = new_status
            if new_status == "reposted":
                item["reposted_at"] = _taiwan_now().strftime("%Y-%m-%d %H:%M:%S")
            changed = True
            break
    if changed:
        save_vault(acc_id, vault)
    return changed


def build_queue_candidate_from_vault(vault_item: Dict[str, Any], rewritten_text: str) -> Dict[str, Any]:
    """將冷卻期滿並完成改寫的 Vault 項目轉為 content_queue 標準素材（保留原圖/原影片不變）"""
    vid = vault_item["id"]
    local_rel = vault_item.get("local_media_path")
    resolved_local = None
    if local_rel:
        cand_path = local_rel if os.path.isabs(local_rel) else os.path.join(BASE_DIR, local_rel)
        if os.path.exists(cand_path):
            resolved_local = cand_path

    return {
        "id": f"repost_{vid}",
        "vault_id": vid,
        "title": rewritten_text.split("\n")[0][:60] or vault_item.get("title", ""),
        "full_content": rewritten_text,
        "prewritten_text": rewritten_text,
        "source_platform": "Threads (7日爆文重製)",
        "author_handle": vault_item.get("author_handle", ""),
        "media_type": vault_item.get("media_type", "TEXT"),
        "media_url": vault_item.get("media_url"),
        "local_media_path": resolved_local,
        "upvotes": int(vault_item.get("upvotes") or 0),
        "is_priority_guide": False,
        "is_vault_repost": True,
        "is_curated_source": True,
        "permalink": vault_item.get("permalink", "")
    }
