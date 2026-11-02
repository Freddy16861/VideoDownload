import re
import asyncio
from typing import Optional, Tuple
from app.extractors.base import ParsedResult
from app.extractors.douyin_engine import extract_douyin
from app.extractors.xhs_engine import extract_xhs
from app.extractors.ytdlp_engine import extract_ytdlp
from app.extractors.kuaishou_engine import extract_kuaishou

PLATFORMS = [
    ("douyin", ["douyin.com", "iesdouyin.com"], "抖音"),
    ("xiaohongshu", ["xiaohongshu.com", "xhslink.com", "xhslink.cn"], "小红书"),
    ("kuaishou", ["kuaishou.com", "kwai.com", "chenzhongtech.com"], "快手"),
    ("youtube", ["youtube.com", "youtu.be"], "YouTube"),
    ("bilibili", ["bilibili.com", "b23.tv"], "哔哩哔哩"),
    ("tiktok", ["tiktok.com"], "TikTok"),
    ("twitter", ["twitter.com", "x.com"], "X / Twitter"),
    ("instagram", ["instagram.com"], "Instagram"),
    ("weibo", ["weibo.com", "weibo.cn"], "微博"),
    ("reddit", ["reddit.com", "redd.it"], "Reddit"),
    ("facebook", ["facebook.com", "fb.watch"], "Facebook"),
    ("vimeo", ["vimeo.com"], "Vimeo"),
    ("soundcloud", ["soundcloud.com"], "SoundCloud"),
]

def extract_first_url(text: str) -> Optional[str]:
    match = re.search(r"https?://[^\s]+", text)
    if match:
        url = match.group(0).strip()
        return re.sub(r'[,;.!?。，！]+$', '', url)
    return None

import urllib.parse

def _match_domain(hostname: str, domain: str) -> bool:
    if not hostname:
        return False
    hostname = hostname.lower()
    domain = domain.lower()
    return hostname == domain or hostname.endswith("." + domain)

def strip_bilibili_locale(url: str) -> str:
    """Bilibili's /en/ and /zh-Hans/ pages are not matched by yt-dlp's Bilibili extractor."""
    parsed = urllib.parse.urlparse(url)
    if not _match_domain(parsed.hostname or '', 'bilibili.com'):
        return url
    path = re.sub(r'^/[a-z]{2}(?:-[A-Za-z]{2,4})?(?=/video/)', '', parsed.path)
    return parsed._replace(path=path).geturl()

def detect_platform(raw_text: str) -> Tuple[str, str]:
    """Returns (platform_key, platform_name) based on parsed URL hostname."""
    url = extract_first_url(raw_text) or raw_text.strip()
    try:
        parsed = urllib.parse.urlparse(url)
        hostname = (parsed.hostname or "").lower()
    except Exception:
        hostname = ""

    if not hostname:
        return "generic", "全网通用解析"

    for key, domains, name in PLATFORMS:
        if any(_match_domain(hostname, d) for d in domains):
            return key, name
    return "generic", "全网通用解析"

async def route_and_parse(raw_text: str) -> ParsedResult:
    clean_url = extract_first_url(raw_text) or raw_text.strip()
    if not clean_url:
        return ParsedResult(
            status="error",
            platform="unknown",
            platform_name="未知",
            error="请输入或粘贴有效的视频网页链接"
        )

    # SSRF Protection: reject local, private, and internal addresses
    from app.services.stream_proxy import is_safe_url
    if len(clean_url) > 4096 or not await asyncio.to_thread(is_safe_url, clean_url):
        return ParsedResult(
            status="error",
            platform="unknown",
            platform_name="未知",
            error="Forbidden: Private or invalid address cannot be accessed"
        )

    # Normalize Bilibili URL tracking params
    parsed_url=urllib.parse.urlparse(strip_bilibili_locale(clean_url))
    if _match_domain(parsed_url.hostname or '', 'bilibili.com') and parsed_url.path.startswith('/video/'):
        params=urllib.parse.parse_qs(parsed_url.query)
        page=params.get('p',[''])[0]
        query=urllib.parse.urlencode({'p':page}) if page.isdigit() else ''
        clean_url=parsed_url._replace(query=query,fragment='').geturl()

    platform_key, _ = detect_platform(clean_url)

    if platform_key == "douyin":
        res = await extract_douyin(clean_url)
    elif platform_key == "xiaohongshu":
        res = await extract_xhs(clean_url)
    elif platform_key == 'kuaishou':
        res = await extract_kuaishou(clean_url)
    else:
        # All overseas platforms + Bilibili + Weibo + other 1800+ sites go to yt-dlp
        res = await extract_ytdlp(clean_url, platform_hint=platform_key)

    res.original_url = clean_url
    return res
