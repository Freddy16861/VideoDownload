import asyncio
import re
import urllib.parse
from typing import Optional
import yt_dlp
from app.services.safe_http import SecureYoutubeDL
from app.extractors.base import GalleryItem, ParsedResult, StreamFormat
from app.config import COOKIE_FILES, HTTP_PROXY, DEFAULT_UA

def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return cleaned[:100] or "video"

def _extract_impl(url: str, platform_hint: str = "generic") -> ParsedResult:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "ignoreerrors": False,
        "socket_timeout": 15,
        "retries": 2,
        "extractor_retries": 2,
        "noplaylist": True,
        "playlistend": 20,
        "proxy": "",
        "cachedir": False,
        "js_runtimes": {"node": {}},
        "orbit_platform": platform_hint,
    }

    if platform_hint == "bilibili":
        ydl_opts["http_headers"] = {
            "Referer": "https://www.bilibili.com/",
            "User-Agent": DEFAULT_UA,
        }
    else:
        ydl_opts["http_headers"] = {
            "User-Agent": DEFAULT_UA,
        }


    cookie_path = COOKIE_FILES.get(platform_hint)
    if cookie_path and cookie_path.exists():
        ydl_opts["cookiefile"] = str(cookie_path)

    try:
        with SecureYoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        return ParsedResult(
            status="error",
            platform=platform_hint,
            platform_name=platform_hint.capitalize(),
            error=f"解析失败: {str(e)}"
        )

    if not info:
        return ParsedResult(
            status="error",
            platform=platform_hint,
            platform_name=platform_hint.capitalize(),
            error="未能获取视频数据"
        )

    title = info.get("title") or "Unknown Title"
    author = info.get("uploader") or info.get("channel") or info.get("creator") or ""
    cover = info.get("thumbnail") or ""
    raw_duration = info.get("duration")
    duration = int(raw_duration) if raw_duration is not None else None
    sanitized = sanitize_filename(title)
    encoded_url = urllib.parse.quote(url)
    encoded_title = urllib.parse.quote(sanitized)

    raw_formats = info.get("formats") or []
    formats: list[StreamFormat] = []
    
    def get_effective_res(fmt):
        h = fmt.get("height") or 0
        w = fmt.get("width") or 0
        if h > 0 and w > 0:
            return min(h, w)
        return h or w or 0

    # Filter valid formats: no mhtml, no storyboards, effective res >= 144
    valid_video_formats = [
        f for f in raw_formats
        if get_effective_res(f) >= 144
        and f.get("ext") not in ("mhtml", "storyboard")
        and f.get("protocol") not in ("mhtml",)
    ]

    # Find available effective resolutions
    available_res = sorted(
        list(set(get_effective_res(f) for f in valid_video_formats if get_effective_res(f) > 0)),
        reverse=True
    )

    # Standard heights to display
    target_heights = [2160, 1440, 1080, 720, 480, 360]
    heights_to_show = []

    for th in target_heights:
        # Match if available
        matched = [r for r in available_res if r == th or (th == 1080 and 1080 <= r < 1440)]
        if matched and th not in heights_to_show:
            heights_to_show.append(th)

    if not heights_to_show and available_res:
        heights_to_show = available_res[:4]

    # Calculate approximate audio track size for DASH formats
    audio_formats = [f for f in raw_formats if f.get("vcodec") == "none" and (f.get("filesize") or f.get("filesize_approx"))]
    a_size = 0
    if audio_formats:
        a_size = audio_formats[0].get("filesize") or audio_formats[0].get("filesize_approx") or 0

    # Build download options for YouTube / DASH platforms
    for h in heights_to_show:
        if h >= 2160:
            label = "4K 超清 (MP4)"
        elif h >= 1440:
            label = "2K 超清 (MP4)"
        elif h >= 1080:
            label = "1080P 高清 (MP4)"
        elif h >= 720:
            label = "720P 高清 (MP4)"
        elif h >= 480:
            label = "480P 标清 (MP4)"
        else:
            label = f"{h}P 标清 (MP4)"

        download_api_url = f"/api/download?url={encoded_url}&quality={h}&title={encoded_title}&platform={platform_hint}"

        # Find representative direct format URL matching effective resolution
        matching_f = next((f for f in valid_video_formats if get_effective_res(f) == h), None)
        if not matching_f and h == 1080:
            matching_f = next((f for f in valid_video_formats if 1080 <= get_effective_res(f) < 1440), None)
        if not matching_f:
            matching_f = next((f for f in valid_video_formats if abs(get_effective_res(f) - h) <= 60), None)

        direct_u = matching_f.get("url") if matching_f else url
        v_size = matching_f.get("filesize") or matching_f.get("filesize_approx") or 0 if matching_f else 0
        total_est = (v_size + a_size) if v_size else None

        formats.append(StreamFormat(
            id=str(h),
            label=label,
            ext="mp4",
            quality=str(h),
            filesize=total_est,
            direct_url=direct_u or url,
            download_url=download_api_url,
            is_audio_only=False,
            need_proxy=True
        ))

    # Fallback for platforms with named/non-height video formats (e.g. Facebook sd/hd, Instagram, etc.)
    if not heights_to_show:
        format_ids = [f.get("format_id") for f in raw_formats if f.get("format_id")]
        matching_hd = next((f for f in raw_formats if f.get("format_id") == "hd"), None)
        hd_size = matching_hd.get("filesize") or matching_hd.get("filesize_approx") if matching_hd else None
        matching_sd = next((f for f in raw_formats if f.get("format_id") == "sd"), None)
        sd_size = matching_sd.get("filesize") or matching_sd.get("filesize_approx") if matching_sd else None

        if "hd" in format_ids:
            formats.append(StreamFormat(
                id="hd",
                label="HD 高清原画 (MP4)",
                ext="mp4",
                quality="1080",
                filesize=hd_size,
                direct_url=url,
                download_url=f"/api/download?url={encoded_url}&quality=1080&title={encoded_title}&platform={platform_hint}",
                is_audio_only=False,
                need_proxy=True
            ))
        if "sd" in format_ids:
            formats.append(StreamFormat(
                id="sd",
                label="SD 标清 (MP4)",
                ext="mp4",
                quality="480",
                filesize=sd_size,
                direct_url=url,
                download_url=f"/api/download?url={encoded_url}&quality=480&title={encoded_title}&platform={platform_hint}",
                is_audio_only=False,
                need_proxy=True
            ))
        if not formats and (raw_formats or info.get("url")):
            best_f = raw_formats[-1] if raw_formats else {}
            best_sz = best_f.get("filesize") or best_f.get("filesize_approx")
            formats.append(StreamFormat(
                id="best",
                label="原画高清 (MP4)",
                ext="mp4",
                quality="1080",
                filesize=best_sz,
                direct_url=info.get("url") or url,
                download_url=f"/api/download?url={encoded_url}&quality=1080&title={encoded_title}&platform={platform_hint}",
                is_audio_only=False,
                need_proxy=True
            ))

    # Add MP3 extraction option
    matching_audio = next((f for f in raw_formats if f.get("vcodec") == "none" and f.get("url")), None)
    audio_direct_url = matching_audio.get("url") if matching_audio else None

    audio_api_url = f"/api/download?url={encoded_url}&quality=audio&is_audio=true&title={encoded_title}&platform={platform_hint}"
    audio_available = bool(raw_formats or info.get('url')) and not (raw_formats and all(f.get('acodec') == 'none' for f in raw_formats))
    if audio_available:
        formats.append(StreamFormat(
        id="audio_mp3",
        label="提取原声 / 音乐 (MP3 192Kbps)",
        ext="mp3",
        quality="audio",
        filesize=a_size if a_size else None,
        direct_url=audio_direct_url or audio_api_url,
        download_url=audio_api_url,
        is_audio_only=True,
        need_proxy=True
        ))

    # Extract multi-item gallery (e.g. Instagram carousels / multi-item posts)
    gallery: list[GalleryItem] = []
    entries = info.get("entries") or []
    if entries:
        for idx, entry in enumerate(entries):
            e_url = entry.get("url") or ""
            e_ext = entry.get("ext") or "mp4"
            e_thumb = ""
            if entry.get("thumbnails"):
                e_thumb = entry.get("thumbnails")[-1].get("url") or ""
            elif entry.get("thumbnail"):
                e_thumb = entry.get("thumbnail") or ""
            e_type = "photo" if e_ext in ("jpg", "jpeg", "png", "webp") else "video"
            gallery.append(GalleryItem(
                type=e_type,
                url=e_url or (entry.get("formats", [{}])[0].get("url", "")),
                thumb=e_thumb or e_url,
                filename=f"{platform_hint}_{idx+1}.{e_ext}"
            ))

    # Default download URL
    default_download = formats[0].download_url if formats else None

    platform_names = {
        "youtube": "YouTube",
        "bilibili": "哔哩哔哩",
        "tiktok": "TikTok",
        "twitter": "X / Twitter",
        "instagram": "Instagram",
        "facebook": "Facebook",
        "kuaishou": "快手",
        "weibo": "微博",
        "reddit": "Reddit",
        "generic": "通用解析"
    }

    return ParsedResult(
        status="ok",
        platform=platform_hint,
        platform_name=platform_names.get(platform_hint, platform_hint.capitalize()),
        title=title,
        author=author,
        cover=cover,
        duration=duration,
        formats=formats,
        gallery=gallery,
        default_download_url=default_download,
        default_filename=f"{sanitized}.mp4",
        original_url=url
    )

def _extract_sync(url: str, platform_hint: str = 'generic') -> ParsedResult:
    try:
        result=_extract_impl(url,platform_hint)
        if result.status=='ok' and not result.formats and not result.gallery:
            result.status='error'
            result.error='该链接未提供可下载媒体'
        return result
    except Exception as exc:
        return ParsedResult(status='error',platform=platform_hint,platform_name=platform_hint,error='媒体数据解析失败: '+str(exc)[:300])

async def extract_ytdlp(url: str, platform_hint: str = "generic") -> ParsedResult:
    return await asyncio.to_thread(_extract_sync, url, platform_hint)
