import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import yt_dlp
from yt_dlp.utils import ExtractorError
from app.services.safe_http import SecureYoutubeDL, SecureTikTokRH
from app.services import download_manager as dm
from app.extractors.tiktok_browser import TikTokBrowserIE, UpstreamTikTokIE


class TikTokUpgradeTests(unittest.TestCase):
    URL = 'https://www.tiktok.com/@patroxofficial/video/6742501081818877190'

    def test_parser_and_worker_options_both_get_guarded_chrome136(self):
        for options in ({'skip_download': True}, {'outtmpl': 'unused.%(ext)s'}):
            with self.subTest(options=options), SecureYoutubeDL(dict(options, quiet=True,
                    orbit_platform='tiktok', http_headers={'User-Agent': 'old fingerprint'})) as ydl:
                self.assertIsInstance(ydl._request_director.handlers['CurlCFFI'], SecureTikTokRH)
                targets = ydl._get_available_impersonate_targets()
                self.assertTrue(targets)
                self.assertTrue(all(t.client == 'chrome' and t.version == '136' for t,_ in targets))
                self.assertIsInstance(ydl._ies_instances['TikTok'], TikTokBrowserIE)
                self.assertNotEqual(ydl.params['http_headers'].get('User-Agent'), 'old fingerprint')

    def test_ambiguous_status_does_not_diagnose_ip_block_as_fact(self):
        ie = TikTokBrowserIE()
        with patch.object(UpstreamTikTokIE, '_real_extract',
                          side_effect=ExtractorError('Your IP address is blocked from accessing this post')):
            with self.assertRaisesRegex(ExtractorError, '10204.*链接可能已失效'):
                ie._real_extract(self.URL)

    def test_private_login_error_preserved(self):
        original = ExtractorError('You do not have permission to view this post')
        with patch.object(UpstreamTikTokIE, '_real_extract', side_effect=original):
            with self.assertRaises(ExtractorError) as caught:
                TikTokBrowserIE()._real_extract(self.URL)
        self.assertIs(caught.exception, original)

    def test_recommended_video_is_not_accepted_for_requested_id(self):
        with patch.object(UpstreamTikTokIE, '_extract_web_data_and_status',
                          return_value=({'id': '999999', 'video': {}}, 0)):
            with self.assertRaisesRegex(ExtractorError, '其他视频'):
                TikTokBrowserIE()._extract_web_data_and_status(self.URL, '6742501081818877190')

    def test_success_returns_upstream_media_without_substitution(self):
        media = {'id': '6742501081818877190', 'formats': [{'url':'https://public.example/video.mp4'}]}
        with patch.object(UpstreamTikTokIE, '_real_extract', return_value=media):
            self.assertIs(TikTokBrowserIE()._real_extract(self.URL), media)

    def test_mp3_uses_video_audio_instead_of_shorter_music_track(self):
        captured = {}
        def capture(options):
            captured.update(options)
            raise RuntimeError('stop before network')
        with tempfile.TemporaryDirectory() as folder, patch.object(dm, 'TEMP_DIR', Path(folder)), \
                patch.object(dm, 'SecureYoutubeDL', side_effect=capture):
            with self.assertRaisesRegex(RuntimeError, 'stop before network'):
                dm._sync_download(self.URL, str(Path(folder)/'audio.%(ext)s'), is_audio=True, platform='tiktok')
        music = {'format_id':'short-music','url':'https://public.example/music.mp3',
                 'ext':'mp3','vcodec':'none','acodec':'mp3','duration':12}
        video = {'format_id':'full-video','url':'https://public.example/video.mp4',
                 'ext':'mp4','vcodec':'h264','acodec':'aac','duration':27}
        with yt_dlp.YoutubeDL({'quiet':True}) as ydl:
            select = ydl.build_format_selector(captured['format'])
            ctx = {'formats':[music, video], 'has_merged_format':True, 'incomplete_formats':False}
            self.assertEqual([f['format_id'] for f in select(ctx)], ['full-video'])
            self.assertEqual([f['format_id'] for f in select(dict(ctx, formats=[music],has_merged_format=False))], ['short-music'])


if __name__ == '__main__':
    unittest.main()
