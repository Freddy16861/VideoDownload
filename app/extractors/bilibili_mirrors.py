"""Retain Bilibili's supplied CDN alternatives without rewriting signed URLs."""
from copy import deepcopy
import re

from yt_dlp.extractor.bilibili import BiliBiliIE as UpstreamBilibiliIE
from yt_dlp.downloader.http import HttpFD
from yt_dlp.networking.exceptions import TransportError

BACKUPS = 'orbit_backup_urls'


class CompleteResponse:
    """A short EOF is a failed piece, not a successful empty next fragment."""
    def __init__(self, response):
        self.response = response
        self.received = 0
        length = response.headers.get('Content-Length')
        self.expected = int(length) if length and length.isdigit() and not response.headers.get('Content-Encoding') else None
        interval=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
        if self.expected is None and interval and not response.headers.get('Content-Encoding'):
            self.expected=int(interval[2])-int(interval[1])+1

    def __getattr__(self, name):
        return getattr(self.response, name)

    def read(self, amount=None):
        if self.expected is not None and self.received >= self.expected:
            return b''
        data = self.response.read(amount)
        if not data and self.expected is not None and self.received < self.expected:
            raise TransportError('Bilibili CDN response ended before the advertised byte count')
        if self.expected is not None and self.received+len(data)>self.expected:
            raise TransportError('Bilibili CDN response exceeded advertised byte count')
        self.received += len(data)
        return data


class RangeValidator:
    def __init__(self):
        self.resources={}

    def validate(self, request, response):
        value=request.headers.get('Range')
        if not value:
            return
        wanted=re.fullmatch(r'bytes=(\d+)-(\d*)',value)
        if not wanted:
            raise TransportError('Invalid requested byte range')
        start=int(wanted[1]);end=int(wanted[2]) if wanted[2] else None
        if response.headers.get('Content-Encoding','identity').lower()!='identity':
            raise TransportError('Range response uses unexpected content encoding')
        actual=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
        if response.status==200 and start==0:
            length=response.headers.get('Content-Length','')
            if length.isdigit() and end is not None and 0<int(length)<=end+1:
                return
        if response.status!=206 or not actual:
            raise TransportError('Range response missing or ignored by media source')
        first,last,total=map(int,actual.groups())
        length=response.headers.get('Content-Length')
        if (first!=start or last<first or total<=last or
                (end is not None and last!=min(end,total-1)) or
                (length is not None and (not length.isdigit() or int(length)!=last-first+1))):
            raise TransportError('Range response does not match requested byte interval')
        identity=(total,response.headers.get('ETag'),response.headers.get('Last-Modified'))
        previous=self.resources.get(request.url)
        if previous and (previous[0]!=total or any(a and b and a!=b for a,b in zip(previous[1:],identity[1:]))):
            raise TransportError('Media source changed during range download')
        self.resources[request.url]=identity if not previous else (total,identity[1] or previous[1],identity[2] or previous[2])


class OwnedHttpFD(HttpFD):
    """Close files even when HTTP retry exhaustion leaves upstream closures alive."""
    def sanitize_open(self, filename, open_mode):
        stream, actual = super().sanitize_open(filename, open_mode)
        if actual != '-':
            self._owned_streams.append(stream)
        return stream, actual

    def real_download(self, filename, info_dict):
        self._owned_streams = []
        responses = []
        validator=RangeValidator()
        original_open = self.ydl.urlopen
        def checked_open(request):
            response = original_open(request)
            responses.append(response)
            validator.validate(request,response)
            return CompleteResponse(response)
        self.ydl.urlopen = checked_open
        try:
            return super().real_download(filename, info_dict)
        finally:
            self.ydl.urlopen = original_open
            for stream in self._owned_streams:
                stream.close()
            for response in responses:
                response.close()


class BilibiliMirrorsIE(UpstreamBilibiliIE):
    @classmethod
    def ie_key(cls):
        return UpstreamBilibiliIE.ie_key()

    def extract_formats(self, play_info):
        formats = super().extract_formats(play_info)
        dash = play_info.get('dash') or {}
        nodes = list(dash.get('video') or []) + list(dash.get('audio') or [])
        nodes += list((dash.get('dolby') or {}).get('audio') or [])
        if (dash.get('flac') or {}).get('audio'):
            nodes.append(dash['flac']['audio'])
        alternatives = {}
        for node in nodes:
            primary = node.get('baseUrl') or node.get('base_url') or node.get('url')
            backups = node.get('backupUrl') or node.get('backup_url') or []
            if isinstance(backups, str):
                backups = [backups]
            alternatives[primary] = list(dict.fromkeys(
                url for url in backups if isinstance(url, str) and url.startswith(('https://', 'http://')) and url != primary))[:3]
        for fmt in formats:
            if alternatives.get(fmt.get('url')):
                fmt[BACKUPS] = alternatives[fmt['url']]
        return formats


def media_attempts(info):
    """Only substitute URLs; preserve selected format IDs, codecs and quality."""
    nodes = [info, *(info.get('requested_formats') or [])]
    count = max((len(node.get(BACKUPS) or []) for node in nodes), default=0)
    for index in range(-1, min(count, 3)):
        attempt = deepcopy(info)
        if index >= 0:
            for node in [attempt, *(attempt.get('requested_formats') or [])]:
                backups = node.get(BACKUPS) or []
                if backups:
                    node['url'] = backups[min(index, len(backups) - 1)]
        yield attempt


def connection_failure(error):
    from app.services.errors import classify
    return classify(error).code in ('network','rate_limited','source_expired','access_denied')
