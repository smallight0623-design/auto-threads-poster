import os
import sys
import yt_dlp

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def fetch_top_youtube_videos(query: str, min_views: int = 5000, limit: int = 10, max_duration_sec: int = 180) -> list:
    """
    透過 yt-dlp 免登入採集 YouTube 近期熱門短片 / Shorts 精華，
    篩選觀看數達標且片長 <= max_duration_sec 秒的影片以利 Threads 上傳。
    """
    search_queries = [f"ytsearch{limit + 6}:{query} shorts", f"ytsearch{limit}:{query}"]
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
    }

    seen_ids = set()
    posts = []

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        for sq in search_queries:
            try:
                info = ydl.extract_info(sq, download=False)
            except Exception as e:
                print(f"⚠️ [YouTube Scraper] 搜尋警告 ({sq}): {e}")
                continue

            entries = (info or {}).get("entries") or []
            for entry in entries:
                if not entry:
                    continue
                vid = entry.get("id")
                if not vid or vid in seen_ids:
                    continue

                views = int(entry.get("view_count") or 0)
                duration = int(entry.get("duration") or 0)

                if views < min_views:
                    continue
                # Threads 上傳影片建議控制在 3 分鐘內以兼顧轉碼速度與吸睛度
                if duration <= 0 or duration > max_duration_sec:
                    continue

                title = (entry.get("title") or "").strip()
                if not title:
                    continue

                seen_ids.add(vid)
                video_url = entry.get("url") or f"https://www.youtube.com/watch?v={vid}"
                if not video_url.startswith("http"):
                    video_url = f"https://www.youtube.com/watch?v={vid}"

                desc = (entry.get("description") or "").strip()
                full_content = f"{title}\n\n{desc[:400]}".strip() if desc else title

                posts.append({
                    "id": f"yt_{vid}",
                    "title": title,
                    "full_content": full_content,
                    "upvotes": views,
                    "replies_count": 0,
                    "media_type": "VIDEO",
                    "media_url": video_url,
                    "permalink": video_url,
                    "source_platform": "YouTube"
                })
                if len(posts) >= limit:
                    break
            if len(posts) >= limit:
                break

    posts.sort(key=lambda x: x["upvotes"], reverse=True)
    print(f"✅ [YouTube Scraper] 成功採集 {len(posts)} 支符合門檻 (≥{min_views} 觀看, ≤{max_duration_sec}秒) 之影片！")
    return posts[:limit]


def _normalize_youtube_channel_url(channel: str) -> tuple:
    """將 @handle 或頻道網址正規化為 (label, shorts_url)"""
    raw = str(channel or "").strip().rstrip("/")
    if not raw:
        return "", ""
    if raw.startswith("http"):
        label = raw.split("/@")[-1].split("/")[0] if "/@" in raw else raw.split("/")[-1]
        if "/shorts" not in raw and "/videos" not in raw:
            return label, f"{raw}/shorts"
        return label, raw
    clean_handle = raw.lstrip("@")
    return f"@{clean_handle}", f"https://www.youtube.com/@{clean_handle}/shorts"


def fetch_youtube_channel_videos(channels: list, min_views: int = 1000, limit_per_channel: int = 5, max_duration_sec: int = 180) -> list:
    """
    只從使用者指定的 YouTube 精選頭部頻道抓取近期短片 / 精華影片。
    """
    targets = [c for c in (channels or []) if c and str(c).strip()]
    if not targets:
        return []

    flat_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
        "playlistend": max(limit_per_channel * 3, 10),
    }
    detail_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
    }

    seen_ids = set()
    all_posts = []

    with yt_dlp.YoutubeDL(flat_opts) as ydl_flat, yt_dlp.YoutubeDL(detail_opts) as ydl_detail:
        for ch in targets:
            label, ch_url = _normalize_youtube_channel_url(ch)
            if not ch_url:
                continue
            try:
                info = ydl_flat.extract_info(ch_url, download=False)
            except Exception as e:
                print(f"⚠️ [YouTube Curated] 頻道 {label} 讀取失敗: {e}")
                continue

            entries = (info or {}).get("entries") or []
            added_for_ch = 0
            for entry in entries:
                if not entry:
                    continue
                vid = entry.get("id")
                if not vid or vid in seen_ids:
                    continue

                video_url = entry.get("url") or f"https://www.youtube.com/watch?v={vid}"
                if not video_url.startswith("http"):
                    video_url = f"https://www.youtube.com/watch?v={vid}"

                views = int(entry.get("view_count") or 0)
                duration = int(entry.get("duration") or 0)
                title = (entry.get("title") or "").strip()
                desc = (entry.get("description") or "").strip()

                if (views <= 0 or duration <= 0) and video_url:
                    try:
                        full_info = ydl_detail.extract_info(video_url, download=False) or {}
                        views = int(full_info.get("view_count") or views or 0)
                        duration = int(full_info.get("duration") or duration or 0)
                        title = (full_info.get("title") or title).strip()
                        desc = (full_info.get("description") or desc).strip()
                    except Exception:
                        pass

                if views < min_views or duration <= 0 or duration > max_duration_sec or not title:
                    continue

                seen_ids.add(vid)
                full_content = f"{title}\n\n{desc[:400]}".strip() if desc else title
                all_posts.append({
                    "id": f"yt_{vid}",
                    "title": title,
                    "full_content": full_content,
                    "upvotes": views,
                    "replies_count": 0,
                    "media_type": "VIDEO",
                    "media_url": video_url,
                    "permalink": video_url,
                    "author_handle": label,
                    "is_curated_source": True,
                    "source_platform": "YouTube"
                })
                added_for_ch += 1
                if added_for_ch >= limit_per_channel:
                    break
            print(f"✅ [YouTube Curated] {label} 採集 {added_for_ch} 支達標影片 (≥{min_views} 觀看)")

    all_posts.sort(key=lambda x: x["upvotes"], reverse=True)
    return all_posts


if __name__ == "__main__":
    items = fetch_top_youtube_videos("Monster Hunter Wilds", min_views=1000, limit=5)
    for it in items:
        print(f"- [{it['id']}] ({it['upvotes']} views) {it['title'][:50]} -> {it['media_url']}")
