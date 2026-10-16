import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from yt_dlp.networking import Request
from yt_dlp.networking.exceptions import HTTPError
from yt_dlp.utils import ExtractorError
from app.services import safe_http as net
from app.extractors.reddit_guest import RedditGuestIE, RedditPostParser, UpstreamRedditIE, reddit_failure


class GuardedBrowserTests(unittest.TestCase):
    def setUp(self):
        self.ydl = net.SecureYoutubeDL({'orbit_platform': 'reddit', 'quiet': True, 'proxy': ''})
        self.addCleanup(self.ydl.close)
        self.handler = self.ydl._request_director.handlers['CurlCFFI']
        self.session = Mock()
        self.instance = patch.object(self.handler, '_get_instance', return_value=self.session)
        self.instance.start(); self.addCleanup(self.instance.stop)
        self.adapter = patch.object(net, 'CurlCFFIResponseAdapter', side_effect=lambda response: response)
        self.adapter.start(); self.addCleanup(self.adapter.stop)

    def response(self, status=200, location=None):
        return SimpleNamespace(status=status, reason='fixture', headers={'Location': location} if location else {}, close=Mock())

    def test_redirect_private_target_is_never_requested(self):
        redirect = self.response(302, 'http://127.0.0.1/admin')
        self.session.request.return_value = redirect
        with patch.object(net, 'public_addresses', side_effect=[
                ('public.example', 443, ['93.184.216.34']), net.UnsafeURL('private')]):
            with self.assertRaises(net.UnsafeURL):
                self.handler._send(Request('https://public.example/a'))
        self.session.request.assert_called_once()
        redirect.close.assert_called_once()
        self.assertIn(unittest.mock.call(net.CurlOpt.RESOLVE, [b'public.example:443:93.184.216.34']),
                      self.session.curl.setopt.call_args_list)
        self.assertFalse(self.session.request.call_args.kwargs['allow_redirects'])

    def test_cross_origin_redirect_removes_credentials_and_post_body(self):
        self.session.request.side_effect = [self.response(302, 'https://other.example/final'), self.response()]
        with patch.object(net, 'public_addresses', side_effect=[
                ('public.example', 443, ['93.184.216.34']), ('other.example', 443, ['93.184.216.35'])]):
            self.handler._send(Request('https://public.example/a', data=b'secret',
                headers={'Cookie': 'auth=secret', 'Authorization': 'secret', 'Content-Type': 'text/plain'}))
        final = self.session.request.call_args.kwargs
        self.assertEqual(final['method'], 'GET'); self.assertIsNone(final['data'])
        self.assertFalse({'cookie', 'authorization', 'content-type'} & {k.lower() for k in final['headers']})
        self.assertEqual(self.session.curl.setopt.call_args_list[-1],
                         unittest.mock.call(net.CurlOpt.RESOLVE, [b'other.example:443:93.184.216.35']))

    def test_forbidden_response_is_preserved_for_extractor(self):
        response = self.response(403)
        self.session.request.return_value = response
        with patch.object(net, 'public_addresses', return_value=('public.example',443,['93.184.216.34'])):
            with self.assertRaises(HTTPError) as caught:
                self.handler._send(Request('https://public.example/a'))
        self.assertIs(caught.exception.response, response)

    def test_non_reddit_platform_keeps_existing_transport(self):
        with net.SecureYoutubeDL({'orbit_platform': 'youtube', 'quiet': True}) as ydl:
            self.assertEqual(list(ydl._request_director.handlers), ['Urllib'])


class RedditFallbackTests(unittest.TestCase):
    URL = 'https://www.reddit.com/r/test/comments/abc123/target_title/'
    PAGE = '''<shreddit-post id="t3_other" post-title="wrong"><shreddit-player src="https://v.redd.it/wrong/HLSPlaylist.m3u8"></shreddit-player></shreddit-post>
        <shreddit-post id="t3_abc123" post-title="Target &amp; title" author="guest">
        <shreddit-player post-id="t3_abc123" src="https://v.redd.it/right/HLSPlaylist.m3u8?f=hd&amp;x=1"></shreddit-player>
        </shreddit-post><shreddit-player src="https://v.redd.it/recommendation/HLSPlaylist.m3u8"></shreddit-player>'''

    def test_only_target_post_player_is_selected(self):
        parser = RedditPostParser('abc123'); parser.feed(self.PAGE)
        self.assertEqual(parser.post['post-title'], 'Target & title')
        self.assertEqual(len(parser.players), 1)
        self.assertEqual(parser.players[0]['src'], 'https://v.redd.it/right/HLSPlaylist.m3u8?f=hd&x=1')

    def test_missing_target_never_uses_recommendations(self):
        parser = RedditPostParser('missing'); parser.feed(self.PAGE)
        self.assertIsNone(parser.post); self.assertEqual(parser.players, [])

    def test_json_denial_falls_back_to_same_post_and_preserves_audio_formats(self):
        with net.SecureYoutubeDL({'orbit_platform': 'reddit', 'quiet': True}) as ydl:
            ie = RedditGuestIE(ydl)
            formats = [{'url':'https://v.redd.it/right/video.mp4', 'acodec':'aac'}]
            with (patch.object(UpstreamRedditIE, '_real_extract', side_effect=ExtractorError('Account authentication is required')),
                 patch.object(ie, '_download_webpage', return_value=self.PAGE) as page,
                 patch.object(ie, '_extract_m3u8_formats_and_subtitles', return_value=(formats, {}))):
                result = ie._real_extract(self.URL)
            self.assertEqual(result['id'], 'right'); self.assertEqual(result['formats'], formats)
            self.assertIn('/abc123/target_title/', page.call_args.args[0])

    def test_private_community_does_not_try_public_fallback(self):
        ie = RedditGuestIE()
        with (patch.object(UpstreamRedditIE, '_real_extract', side_effect=ExtractorError('Private subreddit')),
              patch.object(ie, '_download_webpage') as page):
            with self.assertRaisesRegex(ExtractorError, '私密'):
                ie._real_extract(self.URL)
            page.assert_not_called()

    def test_guest_rejection_is_not_reported_as_account_requirement(self):
        self.assertIn('访客验证失败', reddit_failure('Account authentication is required'))
        self.assertIn('当前网络', reddit_failure('HTTP Error 403'))


if __name__ == '__main__':
    unittest.main()
