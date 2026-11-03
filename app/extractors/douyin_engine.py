import asyncio
import json
import re
import urllib.parse
from typing import Optional
from app.services.safe_http import safe_get, cookie_header

from app.extractors.base import GalleryItem, ParsedResult, StreamFormat
from app.extractors.douyin_browser import BrowserUnavailable, PostUnavailable, cached_aweme, fetch_aweme
from app.extractors.ytdlp_engine import _extract_sync

# Classified as `douyin_cookie`: the UI then explains how to export cookies.
DOUYIN_COOKIE_ERROR = "抖音需要 Cookie：未能通过本机 Edge/Chrome 自动读取作品，请配置 cookies/douyin.txt 后重试。"

# Public mobile feed endpoints observed in ucmao/media-parser (MIT).
# HTTP still uses our checked, pinned transport with certificate verification.
FEED_ENDPOINTS = ('https://api5-normal-c-hl.amemv.com/aweme/v1/feed/',
                  'https://aweme.snssdk.com/aweme/v1/feed/')
FEED_UA = ('com.ss.android.ugc.aweme/290101 (Linux; U; Android 10; zh_CN; Pixel 4; '
           'Build/QQ3A.200805.001; Cronet/TTNetVersion:5f9037be 2023-01-13 QuicVersion:4668bb42 2022-11-21)')

def _mobile_detail(aweme_id):
    for endpoint in FEED_ENDPOINTS:
        try:
            response=safe_get(endpoint+'?'+urllib.parse.urlencode({'aweme_id':aweme_id,'aid':'1128'}),
                              headers={'User-Agent':FEED_UA},timeout=8)
            if response.status_code != 200:continue
            data=response.json()
            if data.get('status_code') not in (None,0):continue
            for item in data.get('aweme_list') or []:
                # Feed responses also contain recommendations: never substitute one.
                if isinstance(item,dict) and str(item.get('aweme_id') or '')==aweme_id:
                    result=_build_result_from_aweme(item)
                    if result.status=='ok':return result
        except (ValueError,TypeError,KeyError,RuntimeError,OSError):
            continue
        except Exception:
            continue
    return None

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1"
)

DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)

def extract_url_from_text(raw_text: str) -> Optional[str]:
    match = re.search(r"https?://[^\s]+", raw_text)
    if match:
        url = match.group(0).strip()
        # Clean trailing punctuation
        return re.sub(r'[,;.!?。，！]+$', '', url)
    return None

def resolve_redirect(short_url: str) -> str:
    try:
        r = safe_get(
            short_url,
            platform='douyin',
            headers={"User-Agent": MOBILE_UA},
            allow_redirects=True,
            timeout=8,
            impersonate="chrome120"
        )
        return r.url
    except Exception:
        return short_url

def extract_aweme_id(canonical_url: str) -> Optional[str]:
    # e.g. https://www.douyin.com/video/7423521360156937482 or /note/7423521360156937482
    match = re.search(r"/(?:video|note|slides)/(\d+)", canonical_url)
    if match:
        return match.group(1)
    # query parameter fallback: ?modal_id=...
    match = re.search(r"modal_id=(\d+)", canonical_url)
    if match:
        return match.group(1)
    return None

def _extract_douyin_sync(raw_input: str) -> ParsedResult:
    url = extract_url_from_text(raw_input) or raw_input.strip()
    if not url:
        return ParsedResult(status="error", platform="douyin", platform_name="抖音", error="未检测到有效链接")

    # Known IDs do not require fetching the PC page (often just an empty shell).
    canonical_url = url if extract_aweme_id(url) else resolve_redirect(url)
    aweme_id = extract_aweme_id(canonical_url)

    if aweme_id:
        cached=cached_aweme(aweme_id)
        if cached:return _build_result_from_aweme(cached)
        result=_mobile_detail(aweme_id)
        if result:return result

    # Strategy 1: Fetch mobile share page (most reliable for unwatermarked video and photo albums)
    if aweme_id:
        try:
            share_url = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
            resp = safe_get(
                share_url,
                platform='douyin',
                headers={"User-Agent": MOBILE_UA, "Referer": "https://www.iesdouyin.com/", "Cookie":cookie_header('douyin')},
                impersonate="chrome120",
                timeout=8
            )
            if resp.status_code == 200:
                # Look for window._ROUTER_DATA
                match = re.search(r"window\._ROUTER_DATA\s*=\s*(.*?);?\s*</script>", resp.text, re.S)
                if match:
                    raw_json = match.group(1).strip()
                    router_data = json.loads(raw_json)
                    loader_data = router_data.get("loaderData", {})
                    
                    # Search inside loaderData for videoInfo or aweme item
                    for key, val in loader_data.items():
                        if isinstance(val, dict):
                            item_list = val.get("videoInfoRes", {}).get("item_list", []) or val.get("itemList", [])
                            for item in item_list:
                                if str(item.get('aweme_id') or '') == aweme_id:
                                    return _build_result_from_aweme(item)
        except Exception:
            pass

    # Strategy 2: Fallback to yt-dlp's native Douyin extractor
    ytdlp_res = _extract_sync(canonical_url, platform_hint="douyin")
    if ytdlp_res.status == "ok" and ytdlp_res.formats:
        ytdlp_res.platform_name = "抖音"
        return ytdlp_res

    # Strategy 3: let the user's own Edge/Chrome (hidden) load the post page.
    if aweme_id:
        try:
            return _build_result_from_aweme(fetch_aweme(aweme_id))
        except PostUnavailable as exc:
            return ParsedResult(status="error", platform="douyin", platform_name="抖音", error=str(exc))
        except BrowserUnavailable:
            pass

    return ParsedResult(
        status="error",
        platform="douyin",
        platform_name="抖音",
        error=DOUYIN_COOKIE_ERROR
    )

def _build_result_from_aweme(item: dict) -> ParsedResult:
    desc = item.get("desc") or "抖音视频"
    author_info = item.get("author") or {}
    nickname = author_info.get("nickname") or ""
    avatar = author_info.get("avatar_thumb", {}).get("url_list", [""])[0]
    
    # 1. Check if it's an image album (图集)
    images_raw = item.get("images") or []
    gallery: list[GalleryItem] = []
    for i, img in enumerate(images_raw):
        urls = img.get("url_list") or img.get("download_url_list") or []
        if urls:
            gallery.append(GalleryItem(
                type="photo",
                url=urls[0],
                thumb=urls[0],
                filename=f"douyin_photo_{i+1}.jpg"
            ))

    formats: list[StreamFormat] = []
    video_info = item.get("video") or {}
    cover_urls = video_info.get("cover", {}).get("url_list") or video_info.get("origin_cover", {}).get("url_list") or []
    cover = cover_urls[0] if cover_urls else ""

    # Unwatermarked video streams
    rates=[x for x in video_info.get('bit_rate') or [] if isinstance(x,dict)]
    sources=[{**(x.get('play_addr') or {}),'_bitrate':x.get('bit_rate')} for x in sorted(rates,
             key=lambda x:x.get('bit_rate') or 0,reverse=True)]
    sources.append(video_info.get('play_addr') or {})
    seen=set()
    for source in sources:
        urls=source.get('url_list') or []
        if not urls or urls[0] in seen:continue
        width=source.get('width') or video_info.get('width') or 0
        height=source.get('height') or video_info.get('height') or 0
        quality=min(width,height) if width and height else None
        seen.add(urls[0])
        formats.append(StreamFormat(id='video_'+str(len(formats)),label=f'{quality}P 视频' if quality else '视频原始流',
                                    quality=str(quality) if quality else None,direct_url=urls[0],width=width or None,height=height or None,
                                    bitrate=source.get('_bitrate'),filesize=source.get('data_size') or None))

    # Music / Audio
    if formats:
        formats.append(StreamFormat(
            id="audio",
            label="提取视频原声 (MP3)",
            ext="mp3",
            quality="audio",
            direct_url=formats[0].direct_url,
            is_audio_only=True,
            need_proxy=True
        ))

    if not formats and not gallery:
        return ParsedResult(
            status="error",
            platform="douyin",
            platform_name="抖音",
            error="未在该抖音作品中获取到有效视频或图集数据"
        )

    default_download = formats[0].direct_url if formats else (gallery[0].url if gallery else None)
    clean_title = re.sub(r'[\\/*?:"<>|]', "", desc).strip()[:80] or "douyin_video"

    return ParsedResult(
        status="ok",
        platform="douyin",
        platform_name="抖音",
        title=desc,
        author=nickname,
        avatar=avatar,
        cover=cover,
        duration=(video_info.get('duration') or item.get('duration') or 0)/1000 or None,
        formats=formats,
        gallery=gallery,
        default_download_url=default_download,
        default_filename=f"{clean_title}.mp4" if any(not f.is_audio_only for f in formats) else f"{clean_title}.jpg"
    )

async def extract_douyin(raw_input: str) -> ParsedResult:
    return await asyncio.to_thread(_extract_douyin_sync, raw_input)
