"""A CDN that only serves bounded ranges must still yield an exact full file."""
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from yt_dlp.networking import Response
from yt_dlp.networking.exceptions import TransportError
from app.services import download_manager as dm, safe_http as net
from app.extractors.bilibili_mirrors import BACKUPS


class BilibiliRangeTests(unittest.TestCase):
    def test_short_primary_response_switches_mirror_without_leaking_file_handle(self):
        payload = b'complete-media' * 50000
        hosts = []
        def serve(handler, request):
            match = re.fullmatch(r'bytes=(\d+)-(\d+)', request.headers.get('Range', ''))
            self.assertIsNotNone(match)
            start, end = map(int, match.groups())
            end = min(end, len(payload) - 1)
            primary = 'primary.example' in request.url
            hosts.append('primary' if primary else 'backup')
            body = payload[start:start + 5] if primary else payload[start:end + 1]
            return Response(io.BytesIO(body), request.url, {
                'Content-Length': str(end - start + 1),
                'Content-Range': f'bytes {start}-{end}/{len(payload)}'}, status=206)
        info = {'id': 'fixture', 'title': 'truncated primary fixture', 'formats': [{
            'format_id': '360', 'url': 'https://primary.example/video.mp4', 'ext': 'mp4',
            BACKUPS: ['https://backup.example/video.mp4'],
            'width': 640, 'height': 360, 'vcodec': 'h264', 'acodec': 'aac'}]}
        with tempfile.TemporaryDirectory() as folder, patch.object(dm, 'TEMP_DIR', Path(folder)), patch.object(net.SecureYoutubeDL, 'extract_info', return_value=info), patch.object(net.SecureUrllibRH, '_send', serve), patch.object(dm, '_probe'):
            result = dm._sync_download('https://www.bilibili.com/video/fixture', str(Path(folder) / 'fallback.%(ext)s'), '360', False, 'bilibili', False)
            self.assertEqual(Path(result).read_bytes(), payload)
        self.assertIn('backup', hosts)
        self.assertLessEqual(hosts.count('primary'), 5)

    def test_complete_output_from_cdn_rejecting_large_or_open_ended_reads(self):
        payload = bytes(range(256)) * 5000
        ranges = []
        def serve(handler, request):
            match = re.fullmatch(r'bytes=(\d+)-(\d+)', request.headers.get('Range', ''))
            if not match:
                raise TransportError('Remote end closed connection without response')
            start, end = map(int, match.groups())
            if end - start + 1 > 512 * 1024:
                raise TransportError('Range exceeds the fixture CDN limit')
            end = min(end, len(payload) - 1)
            ranges.append((start, end))
            return Response(io.BytesIO(payload[start:end + 1]), request.url, {
                'Content-Length': str(end - start + 1),
                'Content-Range': f'bytes {start}-{end}/{len(payload)}',
                'Content-Type': 'video/mp4'}, status=206)
        info = {'id': 'fixture', 'title': 'bounded CDN fixture', 'formats': [{
            'format_id': '360', 'url': 'https://cdn.example/video.mp4', 'ext': 'mp4',
            'width': 640, 'height': 360, 'vcodec': 'h264', 'acodec': 'aac'}]}
        with tempfile.TemporaryDirectory() as folder, patch.object(dm, 'TEMP_DIR', Path(folder)), patch.object(net.SecureYoutubeDL, 'extract_info', return_value=info), patch.object(net.SecureUrllibRH, '_send', serve), patch.object(dm, '_probe'):
            result = dm._sync_download('https://www.bilibili.com/video/fixture', str(Path(folder) / 'range.%(ext)s'), '360', False, 'bilibili', False)
            self.assertEqual(Path(result).read_bytes(), payload)
        self.assertGreaterEqual(len(ranges), 3)
        self.assertEqual(ranges[0][0], 0)
        self.assertEqual(ranges[-1][1], len(payload) - 1)


if __name__ == '__main__':
    unittest.main()
