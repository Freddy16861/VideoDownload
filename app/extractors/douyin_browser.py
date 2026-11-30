"""Read a Douyin post through the user's own Edge/Chrome when guest endpoints refuse.

Douyin no longer serves post data to cookie-less requests. A real browser page
mints its own guest cookies and calls the signed detail API; we only read that
response. Each call uses a throwaway profile: nothing is stored, and the user's
browser sessions are never read. No Chromium is bundled.
"""
import json
import logging
import os
import time
import urllib.parse

logger = logging.getLogger(__name__)

CHANNELS = ('msedge', 'chrome')
DETAIL_PATH = '/aweme/v1/web/aweme/detail/'
# Parse and the download worker run in different processes. A second page load
# seconds after the first trips Douyin's rate control, so the worker reuses the
# parse result for a while (the temp cleaner removes it after 10 minutes too).
CACHE_SECONDS = 600


def _cache_file(aweme_id):
    from app.config import DATA_DIR
    return DATA_DIR / 'temp_downloads' / f'douyin-detail-{aweme_id}.json'


def cached_aweme(aweme_id):
    if not str(aweme_id).isdigit():
        return None
    path = _cache_file(aweme_id)
    try:
        if time.time() - path.stat().st_mtime > CACHE_SECONDS:
            return None
        item = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return item if isinstance(item, dict) and str(item.get('aweme_id') or '') == aweme_id else None


def _store(aweme_id, item):
    path = _cache_file(aweme_id)
    temporary = path.with_suffix('.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(item, ensure_ascii=False), encoding='utf-8')
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)


class BrowserUnavailable(RuntimeError):
    """Neither Playwright nor an installed Edge/Chrome could be used."""


class PostUnavailable(RuntimeError):
    """Douyin answered, but without the requested post."""


def _user_agent(native):
    # Keep the browser's real UA (Douyin rejects mismatched ones); only hide headless mode.
    return native.replace('HeadlessChrome', 'Chrome')


def _is_detail(response, aweme_id):
    parsed = urllib.parse.urlsplit(response.url)
    host = parsed.hostname or ''
    return (parsed.path == DETAIL_PATH and (host == 'douyin.com' or host.endswith('.douyin.com')) and
            urllib.parse.parse_qs(parsed.query).get('aweme_id') == [aweme_id])


def fetch_aweme(aweme_id, timeout=25):
    """Return Douyin's own aweme_detail dict for a numeric post id."""
    if not str(aweme_id).isdigit():
        raise PostUnavailable('无效的抖音作品 ID')
    try:
        from playwright.sync_api import sync_playwright, Error as PlaywrightError
    except ImportError as exc:
        raise BrowserUnavailable('缺少浏览器驱动组件') from exc
    with sync_playwright() as p:
        browser = channel = None
        # Local Edge/Chrome remains the default. Server Chromium is explicitly
        # provisioned by the deployment script for Linux ARM64.
        channels = (None,) if os.getenv('FREDDEAZY_BROWSER') == 'chromium' else CHANNELS
        for name in channels:
            try:
                browser = p.chromium.launch(**({'channel':name} if name else {}), headless=True)
                channel = name
                break
            except PlaywrightError:
                continue
        if browser is None:
            raise BrowserUnavailable('未找到 Edge 或 Chrome 浏览器')
        answers, refused = [], []
        try:
            probe = browser.new_page()
            native = probe.evaluate('navigator.userAgent')
            probe.close()
            context = browser.new_context(user_agent=_user_agent(native), locale='zh-CN',
                                          viewport={'width': 1366, 'height': 768})
            page = context.new_page()

            def on_response(response):
                if not _is_detail(response, aweme_id):
                    return
                try:
                    data = response.json()
                except (PlaywrightError, ValueError):
                    data = None
                if isinstance(data, dict):
                    answers.append(data)
                else:
                    refused.append(response.status)
            page.on('response', on_response)
            deadline = time.monotonic() + timeout
            page.goto(f'https://www.douyin.com/video/{aweme_id}', wait_until='commit', timeout=timeout * 1000)
            reloaded = False
            while time.monotonic() < deadline and not any(a.get('status_code') == 0 for a in answers):
                # An early call can be refused (403, empty body) before guest cookies
                # settle; one reload in the same context usually passes.
                if refused and not reloaded and not answers:
                    reloaded = True
                    page.reload(wait_until='commit', timeout=timeout * 1000)
                page.wait_for_timeout(250)
        except PlaywrightError as exc:
            logger.info('Douyin browser fallback failed to load the page (channel=%s)', channel)
            raise BrowserUnavailable('浏览器未能读取作品数据') from exc
        finally:
            browser.close()
    item = next((_post(a, aweme_id) for a in answers if _post(a, aweme_id)), None)
    if item:
        logger.info('Douyin browser fallback succeeded (channel=%s)', channel)
        _store(aweme_id, item)
        return item
    # Only a normal answer (status 0) without the post means it is gone; anything else is a refusal.
    if any(a.get('status_code') == 0 for a in answers):
        logger.info('Douyin browser fallback: post not returned (channel=%s)', channel)
        raise PostUnavailable('抖音作品不存在、已删除或仅作者可见')
    logger.info('Douyin browser fallback got no usable detail response (channel=%s refused=%s answers=%s)',
                channel, refused[:5], [a.get('status_code') for a in answers][:5])
    raise BrowserUnavailable('浏览器未能读取作品数据')


def _post(answer, aweme_id):
    item = answer.get('aweme_detail')
    return item if isinstance(item, dict) and str(item.get('aweme_id') or '') == aweme_id else None
