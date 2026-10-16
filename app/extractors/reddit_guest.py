"""Anonymous Reddit fallback using the target post's public player metadata."""
import json
from html.parser import HTMLParser
from urllib.parse import urlparse

from yt_dlp.extractor.reddit import RedditIE as UpstreamRedditIE
from yt_dlp.utils import ExtractorError, int_or_none, update_url_query


class RedditPostParser(HTMLParser):
    def __init__(self, post_id):
        super().__init__(convert_charrefs=True)
        self.post_id = 't3_' + post_id
        self.post = None
        self.players = []
        self.in_target = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'shreddit-post':
            self.in_target = attrs.get('id') == self.post_id
            if self.in_target:
                self.post = attrs
        elif tag == 'shreddit-player' and self.in_target:
            if attrs.get('post-id', self.post_id) == self.post_id:
                self.players.append(attrs)

    def handle_endtag(self, tag):
        if tag == 'shreddit-post':
            self.in_target = False


def reddit_failure(message):
    """Do not mistake a rejected guest session for proof an account is needed."""
    text = str(message).lower()
    if 'private subreddit' in text or 'private community' in text:
        return 'Reddit 帖子位于私密社区，需要有访问权限的账号'
    if 'quarantined' in text:
        return 'Reddit 社区限制访问，需要已获准访问的账号'
    if any(x in text for x in ('deleted', 'removed', 'not found', '404')):
        return 'Reddit 帖子已删除或不存在'
    if any(x in text for x in ('403', '429', 'blocked', 'ip address')):
        return 'Reddit 拒绝当前网络的匿名访问，请稍后重试或更换网络'
    if '401' in text:
        return 'Reddit 此内容需要账号授权，匿名访问不可用'
    return 'Reddit 访客验证失败，暂时无法匿名读取该帖子'


class RedditGuestIE(UpstreamRedditIE):
    @classmethod
    def ie_key(cls):
        # Replace the upstream entry rather than appending after GenericIE.
        return UpstreamRedditIE.ie_key()

    def _real_initialize(self):
        super()._real_initialize()
        if not self._is_logged_in:
            # A loid alone is no longer sufficient for the public HTML player.
            self._request_webpage('https://www.reddit.com/', None,
                                  'Preparing public Reddit session', fatal=False, impersonate=True)

    def _real_extract(self, url):
        try:
            return super()._real_extract(url)
        except ExtractorError as original:
            reason = str(original).lower()
            if any(x in reason for x in ('private subreddit', 'quarantined', 'deleted', 'removed', '404')):
                raise ExtractorError(reddit_failure(original), expected=True) from original
            # Do not turn a network policy failure into another extraction path.
            if not any(x in reason for x in ('authentication', '403', 'json', 'ip address', '429')):
                raise
        post_id = self._match_valid_url(url).group('id')
        page_url = update_url_query(
            'https://www.reddit.com' + urlparse(url).path, {'raw_json': '1'})
        try:
            page = self._download_webpage(page_url, post_id,
                                          'Reading public Reddit player', impersonate=True)
        except ExtractorError as exc:
            raise ExtractorError(reddit_failure(exc), expected=True) from exc
        parser = RedditPostParser(post_id)
        parser.feed(page)
        if not parser.post or not parser.players:
            # Login buttons occur on every public page; their presence is not
            # evidence that the post requires login. Never use recommended media.
            if not parser.post:
                message = reddit_failure(page) if any(x in page.lower() for x in (
                    'private community', 'blocked by network security', 'too many requests')) else \
                    'Reddit 未提供目标帖子的公开内容，可能已删除或受访问限制'
            else:
                message = '该 Reddit 帖子未提供可匿名下载的视频'
            raise ExtractorError(message, expected=True)
        player = parser.players[0]
        formats, subtitles = [], {}
        video_id = post_id
        source = player.get('src', '')
        # Only Reddit-hosted player data is accepted by this fallback. All
        # manifests, fragments and redirects still go through SecureYoutubeDL.
        if urlparse(source).hostname == 'v.redd.it':
            video_id = urlparse(source).path.split('/')[1]
            formats, subtitles = self._extract_m3u8_formats_and_subtitles(
                source, post_id, 'mp4', m3u8_id='hls', fatal=False)
        try:
            packaged = json.loads(player.get('packaged-media-json', '{}')).get('playbackMp4s', {})
        except (ValueError, AttributeError):
            packaged = {}
        if not isinstance(packaged, dict):
            packaged = {}
        for item in packaged.get('permutations') or []:
            if not isinstance(item, dict):
                continue
            media = item.get('source', {})
            if not isinstance(media, dict):
                continue
            media_url = media.get('url', '')
            if urlparse(media_url).hostname != 'packaged-media.redd.it':
                continue
            dimensions = media.get('dimensions') or {}
            formats.append({
                'format_id': f"http-{len(formats)}", 'url': media_url, 'ext': 'mp4',
                'height': int_or_none(dimensions.get('height')),
                'width': int_or_none(dimensions.get('width')),
                'tbr': int_or_none(media.get('bitrateBps'), scale=1000),
                **({'acodec': 'none'} if 'gif' in player else {}),
            })
        if not formats:
            raise ExtractorError('Reddit 公开视频的媒体清单暂时不可用', expected=True)
        return {
            'id': video_id, 'display_id': post_id,
            'title': parser.post.get('post-title') or player.get('post-title') or post_id,
            'uploader': parser.post.get('author'),
            'thumbnail': player.get('poster'),
            'duration': int_or_none(packaged.get('duration')),
            'formats': formats, 'subtitles': subtitles,
        }
