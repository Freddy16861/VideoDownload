import asyncio
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import yt_dlp
from yt_dlp.utils import DownloadError
from app.extractors.bilibili_mirrors import BilibiliMirrorsIE, BACKUPS, media_attempts, OwnedHttpFD
from yt_dlp.downloader.http import HttpFD
from app.services.safe_http import SecureYoutubeDL, UnsafeURL


class BilibiliMirrorTests(unittest.TestCase):
    def test_failed_downloader_closes_file_even_if_traceback_keeps_it_alive(self):
        retained = {}
        def fail(downloader, filename, info):
            stream, _ = downloader.sanitize_open(filename, 'wb')
            stream.write(b'partial media')
            retained['stream'] = stream
            raise DownloadError('Remote end closed connection without response')
        with tempfile.TemporaryDirectory() as folder, SecureYoutubeDL({'quiet': True}) as ydl:
            path = Path(folder) / 'media.part'
            with patch.object(HttpFD, 'real_download', fail):
                with self.assertRaises(DownloadError):
                    OwnedHttpFD(ydl, {}).real_download(str(path), {})
            self.assertTrue(retained['stream'].closed)
            path.rename(path.with_suffix('.mp4'))

    def test_api_backups_attached_to_the_matching_stream_only(self):
        fixture = {'dash': {'video': [{'baseUrl': 'https://video.example/main', 'backupUrl': ['https://video.example/backup']}],
                            'audio': [{'base_url': 'https://audio.example/main', 'backup_url': ['https://audio.example/backup']}]}}
        with patch('yt_dlp.extractor.bilibili.BilibiliBaseIE.extract_formats', return_value=[
                {'url': 'https://audio.example/main'}, {'url': 'https://video.example/main'}]):
            formats = BilibiliMirrorsIE().extract_formats(fixture)
        self.assertEqual(formats[0][BACKUPS], ['https://audio.example/backup'])
        self.assertEqual(formats[1][BACKUPS], ['https://video.example/backup'])

    def test_retry_preserves_selected_quality_audio_and_signed_query(self):
        original = {'format_id': 'video+audio', 'height': 720,
                    'requested_formats': [
                        {'format_id': 'video', 'height': 720, 'url': 'https://cdn.example/v', BACKUPS: ['https://backup.example/v?token=a%2Bb']},
                        {'format_id': 'audio', 'url': 'https://cdn.example/a', BACKUPS: ['https://backup.example/a?token=c%2Fd']}]}
        attempts = list(media_attempts(original))
        self.assertEqual(attempts[1]['requested_formats'][0]['url'], 'https://backup.example/v?token=a%2Bb')
        self.assertEqual(attempts[1]['requested_formats'][1]['url'], 'https://backup.example/a?token=c%2Fd')
        self.assertEqual(attempts[1]['height'], 720)
        self.assertEqual(attempts[1]['format_id'], 'video+audio')
        self.assertEqual(original['requested_formats'][0]['url'], 'https://cdn.example/v')

    def test_failed_primary_uses_backup_and_updates_successful_result(self):
        info = {'url': 'https://cdn.example/v', 'format_id': '720', BACKUPS: ['https://backup.example/v']}
        def download(attempt):
            if attempt['url'] == 'https://cdn.example/v':
                raise DownloadError('Remote end closed connection without response')
            attempt['filepath'] = 'complete.mp4'
        with SecureYoutubeDL({'orbit_platform': 'bilibili', 'quiet': True}) as ydl, patch('yt_dlp.downloader.get_suitable_downloader', return_value=None), patch.object(yt_dlp.YoutubeDL, 'process_info', side_effect=download) as process:
            ydl.process_info(info)
        self.assertEqual(process.call_count, 2)
        self.assertEqual(info['filepath'], 'complete.mp4')
        self.assertEqual(info['format_id'], '720')

    def test_security_or_postprocessing_errors_are_not_retried(self):
        for error in (UnsafeURL('private destination'), DownloadError('Postprocessing: conversion failed')):
            with SecureYoutubeDL({'orbit_platform': 'bilibili', 'quiet': True}) as ydl, patch('yt_dlp.downloader.get_suitable_downloader', return_value=None), patch.object(yt_dlp.YoutubeDL, 'process_info', side_effect=error) as process:
                with self.assertRaises(type(error)):
                    ydl.process_info({'url': 'https://cdn.example/v', BACKUPS: ['https://backup.example/v']})
                self.assertEqual(process.call_count, 1)

    def test_exhausted_backups_return_failure(self):
        with SecureYoutubeDL({'orbit_platform': 'bilibili', 'quiet': True}) as ydl, patch('yt_dlp.downloader.get_suitable_downloader', return_value=None), patch.object(yt_dlp.YoutubeDL, 'process_info', side_effect=DownloadError('HTTP Error 403')) as process:
            with self.assertRaises(DownloadError):
                ydl.process_info({'url': 'https://cdn.example/v', BACKUPS: ['https://backup.example/v']})
            self.assertEqual(process.call_count, 2)

    def test_locale_page_links_reach_the_bilibili_extractor(self):
        from app.extractors.router import strip_bilibili_locale
        for prefix in ('/en', '/zh-Hans', '/zh-Hant'):
            url = strip_bilibili_locale(f'https://www.bilibili.com{prefix}/video/BV1R1nk6PEb6?p=2')
            self.assertEqual(url, 'https://www.bilibili.com/video/BV1R1nk6PEb6?p=2')
            self.assertTrue(yt_dlp.extractor.bilibili.BiliBiliIE.suitable(url))
        for url in ('https://www.bilibili.com/video/BV1R1nk6PEb6', 'https://example.com/en/video/1'):
            self.assertEqual(strip_bilibili_locale(url), url)

    def test_parse_drops_locale_and_tracking_before_extraction(self):
        from app.extractors import router
        from app.extractors.base import ParsedResult
        seen = {}
        async def fake(url, platform_hint='generic'):
            seen['url'] = url
            return ParsedResult(status='ok', platform='bilibili', platform_name='B')
        with patch.object(router, 'extract_ytdlp', fake), patch('app.services.stream_proxy.is_safe_url', return_value=True):
            result = asyncio.run(router.route_and_parse(
                'https://www.bilibili.com/en/video/BV1R1nk6PEb6?trackid=web_pegasus_0&spm_id_from=333.1007'))
        self.assertEqual(seen['url'], 'https://www.bilibili.com/video/BV1R1nk6PEb6')
        self.assertEqual(result.original_url, seen['url'])


if __name__ == '__main__':
    unittest.main()
