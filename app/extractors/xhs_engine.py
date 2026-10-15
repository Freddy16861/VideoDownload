import asyncio
import json
import re
from typing import Optional
from app.services.safe_http import safe_get, cookie_header
from urllib.parse import urlparse, parse_qs
from yt_dlp.utils import js_to_json

from app.extractors.base import GalleryItem, ParsedResult, StreamFormat

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1"
)

def extract_url_from_text(raw_text: str) -> Optional[str]:
    match = re.search(r"https?://[^\s]+", raw_text)
    if match:
        url = match.group(0).strip()
        return re.sub(r'[,;.!?。，！]+$', '', url)
    return None

def _extract_xhs_sync(raw_input: str) -> ParsedResult:
    url = extract_url_from_text(raw_input) or raw_input.strip()
    if not url:
        return ParsedResult(status="error", platform="xiaohongshu", platform_name="小红书", error="未检测到有效小红书链接")

    try:
        resp = safe_get(
            url,
            platform='xiaohongshu',
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cookie": cookie_header('xiaohongshu'),
                "Referer": "https://www.xiaohongshu.com/"
            },
            impersonate="chrome146",
            allow_redirects=True,
            timeout=8
        )
    except Exception as e:
        return ParsedResult(status="error", platform="xiaohongshu", platform_name="小红书", error=f"网络请求失败: {e}")

    html = resp.text
    if '/404' in urlparse(resp.url).path or '/login' in urlparse(resp.url).path:
        query = parse_qs(urlparse(resp.url).query)
        return ParsedResult(status='error',platform='xiaohongshu',platform_name='小红书',
                            error='平台限制访问或分享链接已失效；请使用有效分享链接，必要时配置本地 Cookie。平台代码：'+query.get('error_code',['unknown'])[0])
    # Parse window.__INITIAL_STATE__
    match = re.search(r"window\.__INITIAL_STATE__\s*=\s*(.*?);?\s*</script>", html, re.S)
    if not match:
        return ParsedResult(
            status="error",
            platform="xiaohongshu",
            platform_name="小红书",
            error="小红书反爬拦截，未获取到笔记内容"
        )

    try:
        raw_json = js_to_json(match.group(1))
        state = json.loads(raw_json)
        note_map = state.get("note", {}).get("noteDetailMap", {})
        target_id = urlparse(resp.url).path.rstrip('/').split('/')[-1]
        note_data = note_map.get(target_id, {}).get("note", {})
        if not note_data:
            # Mobile sharing pages nest the actual note under data.noteData.
            mobile = state.get("noteData", {})
            mobile = mobile.get("data", {}).get("noteData", {}) or mobile
            if mobile.get("noteId") == target_id:
                note_data = mobile
    except Exception as e:
        return ParsedResult(status="error", platform="xiaohongshu", platform_name="小红书", error=f"数据解析失败: {e}")

    title = note_data.get("title") or note_data.get("desc") or "小红书笔记"
    author_info = note_data.get("user") or {}
    author = author_info.get("nickname") or ""
    avatar = author_info.get("avatar") or ""

    formats: list[StreamFormat] = []
    gallery: list[GalleryItem] = []

    # 1. Check if note has a video
    video_info = note_data.get("video") or {}
    stream_info = video_info.get("media", {}).get("stream", {})
    h264_streams = (stream_info.get("h264", []) or []) + (stream_info.get("h265", []) or [])
    
    cover = ""
    image_list = note_data.get("imageList") or []
    if image_list:
        cover = image_list[0].get("urlDefault") or image_list[0].get("infoList", [{}])[0].get("url", "")

    # Sort streams by quality/bitrate/resolution descending
    valid_streams = [s for s in h264_streams if isinstance(s, dict)]
    valid_streams.sort(
        key=lambda s: (
            s.get("videoBitrate") or s.get("bitrate") or 0,
            (s.get("width") or 0) * (s.get("height") or 0)
        ),
        reverse=True
    )

    if valid_streams:
        best_stream = valid_streams[0]
        stream_url = best_stream.get("masterUrl") or (best_stream.get("backupUrls", [""])[0] if best_stream.get("backupUrls") else "")
        if stream_url:
            formats.append(StreamFormat(
                id="original",
                label=f"{min(best_stream.get('width') or 1080,best_stream.get('height') or 1080)}P 视频 (MP4)",
                ext="mp4",
                quality=str(min(best_stream.get('width') or 1080,best_stream.get('height') or 1080)),
                width=best_stream.get('width'),
                height=best_stream.get('height'),
                direct_url=stream_url,
                need_proxy=True
            ))

    # 2. Extract image gallery
    # A video note's imageList is its cover, not a downloadable album.
    for i, img in enumerate(image_list if note_data.get('type') != 'video' else []):
        # Prefer original high-res url
        img_url = img.get("urlDefault") or img.get("url") or ""
        # Remove watermarks if URL has size flags
        if img_url:
            clean_img_url = re.sub(r'!(?:nd_dft_wl_prv|nd_dft_wl).*', '', img_url)
            gallery.append(GalleryItem(
                type="photo",
                url=clean_img_url,
                thumb=clean_img_url,
                filename=f"xhs_image_{i+1}.jpg"
            ))

    if not formats and not gallery:
        return ParsedResult(
            status="error",
            platform="xiaohongshu",
            platform_name="小红书",
            error="未在该小红书笔记中获取到有效视频或图集数据",
            original_url=url
        )

    default_download = formats[0].direct_url if formats else (gallery[0].url if gallery else None)
    clean_title = re.sub(r'[\\/*?:"<>|]', "", title).strip()[:80] or "xhs_media"

    return ParsedResult(
        status="ok",
        platform="xiaohongshu",
        platform_name="小红书",
        title=title,
        author=author,
        avatar=avatar,
        cover=cover,
        formats=formats,
        gallery=gallery,
        default_download_url=default_download,
        default_filename=f"{clean_title}.mp4" if formats else f"{clean_title}.jpg",
        original_url=url
    )

async def extract_xhs(raw_input: str) -> ParsedResult:
    return await asyncio.to_thread(_extract_xhs_sync, raw_input)
