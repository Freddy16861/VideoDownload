"""Public-only outbound HTTP. Validate at connection time, not just at intake."""
import contextvars
import functools
import ipaddress
import socket
from urllib.parse import urlparse, urljoin
from curl_cffi import CurlOpt, requests
import yt_dlp
from yt_dlp.networking._urllib import UrllibRH
from yt_dlp.networking._curlcffi import CurlCFFIRH, CurlCFFIResponseAdapter
from yt_dlp.networking.exceptions import HTTPError, TransportError
from yt_dlp.networking.impersonate import ImpersonateTarget
from yt_dlp.cookies import YoutubeDLCookieJar

COOKIE_DOMAINS={
    'youtube':('youtube.com','youtu.be','googlevideo.com'),
    'bilibili':('bilibili.com','b23.tv','bilivideo.com'),
    'douyin':('douyin.com','iesdouyin.com'),
    'xiaohongshu':('xiaohongshu.com','xhslink.com','xhslink.cn','xhscdn.com'),
    'kuaishou':('kuaishou.com','chenzhongtech.com','kwaicdn.com'),
    'instagram':('instagram.com','cdninstagram.com'),
    'twitter':('twitter.com','x.com','twimg.com'),
    'tiktok':('tiktok.com','tiktokcdn.com'),
    'facebook':('facebook.com','fb.watch','fbcdn.net'),
}

def scoped_cookiejar(path,platform):
    source=YoutubeDLCookieJar(str(path))
    try:
        source.load(ignore_discard=True,ignore_expires=True)
    except Exception:
        raise RuntimeError('Cookie 文件读取失败，请检查 Netscape 格式及有效期') from None
    output=YoutubeDLCookieJar()
    for cookie in source:
        # Cookie-Editor/Netscape exports use zero for session cookies.
        if cookie.expires == 0:
            cookie.expires=None
            cookie.discard=True
        elif cookie.is_expired():
            continue
        domain=cookie.domain.lstrip('.')
        if any(domain==d or domain.endswith('.'+d) for d in COOKIE_DOMAINS.get(platform,())):
            output.set_cookie(cookie)
    return output

class UnsafeURL(ValueError):
    pass

def _public_ip(value):
    ip=ipaddress.ip_address(value)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)

def canonical_url(url):
    p=urlparse(url)
    if p.scheme not in ('http','https') or not p.hostname or p.username is not None or p.password is not None:
        raise UnsafeURL('仅支持公开 HTTP/HTTPS 链接')
    if p.port not in (None,80,443):
        raise UnsafeURL('仅支持标准 HTTP/HTTPS 端口')
    host=p.hostname.rstrip('.').encode('idna').decode('ascii').lower()
    authority=f'[{host}]' if ':' in host else host
    if p.port is not None:
        authority+=':'+str(p.port)
    return p._replace(netloc=authority,fragment='').geturl()

def cookie_header(platform,url=None):
    """Only explicitly supplied Netscape files; never extract browser sessions."""
    from urllib.request import Request
    from app.config import COOKIE_FILES
    path = COOKIE_FILES.get(platform)
    if not path or not path.exists():
        return ''
    jar=scoped_cookiejar(path,platform)
    target=url or 'https://www.'+COOKIE_DOMAINS[platform][0]+'/'
    request=Request(canonical_url(target))
    jar.add_cookie_header(request)
    return request.get_header('Cookie') or ''

def public_addresses(url):
    p = urlparse(canonical_url(url))
    if p.scheme not in ('http', 'https') or not p.hostname or p.username or p.password:
        raise UnsafeURL('仅支持公开 HTTP/HTTPS 链接')
    if p.port not in (None, 80, 443):
        raise UnsafeURL('仅支持标准 HTTP/HTTPS 端口')
    host = p.hostname.rstrip('.').lower()
    if host == 'localhost' or host.endswith(('.local', '.internal')):
        raise UnsafeURL('禁止访问本地或内部地址')
    try:
        records = socket.getaddrinfo(host, p.port or (443 if p.scheme == 'https' else 80), type=socket.SOCK_STREAM)
        ips = list(dict.fromkeys(r[4][0] for r in records))
        if not ips or any(not _public_ip(ip) for ip in ips):
            raise UnsafeURL('禁止访问非公开地址')
    except (socket.gaierror, ValueError) as exc:
        raise UnsafeURL('地址无法解析或不是公开地址') from exc
    return host, p.port or (443 if p.scheme == 'https' else 80), ips

def is_safe_url(url):
    try:
        public_addresses(url)
        return True
    except Exception:
        return False

def safe_get(url, *, headers=None, stream=False, timeout=15, max_redirects=5, method='GET', json_body=None, platform=None, impersonate='chrome120', **kwargs):
    if method not in ('GET', 'POST'):
        raise ValueError('unsupported HTTP method')
    current = canonical_url(url)
    visited = set()
    for hop in range(max_redirects + 1):
        current=canonical_url(current)
        if current in visited:
            raise RuntimeError('下载链接出现循环重定向')
        visited.add(current)
        host, port, ips = public_addresses(current)
        if platform:
            headers={k:v for k,v in (headers or {}).items() if k.lower()!='cookie'}
            value=cookie_header(platform,current)
            if value:headers['Cookie']=value
        # libcurl uses this address for the actual connection; preserve Host/SNI.
        ips.sort(key=lambda ip:':' in ip)
        pinned = ','.join(f'[{ip}]' if ':' in ip else ip for ip in ips)
        curl_options={CurlOpt.PROXY:b''}
        if ':' not in host:  # An IPv6 literal already names its fixed address.
            curl_options[CurlOpt.RESOLVE]=[f'{host}:{port}:{pinned}'.encode()]
        requester = requests.get if method == 'GET' else requests.post
        extra = {'json':json_body} if method == 'POST' else {}
        response = requester(current, headers=headers, stream=True, timeout=timeout,
                                allow_redirects=False, impersonate=impersonate,
                                curl_options=curl_options, **extra)
        if response.status_code not in (301, 302, 303, 307, 308):
            if not stream:
                chunks, count = [], 0
                try:
                    for chunk in response.iter_content(chunk_size=65536):
                        count += len(chunk)
                        if count > 4 * 1024 * 1024:
                            raise RuntimeError('解析页面超过大小限制')
                        chunks.append(chunk)
                    response.content = b''.join(chunks)
                finally:
                    response.close()
            return response
        location = response.headers.get('Location')
        status = response.status_code
        response.close()
        if not location or hop == max_redirects:
            raise RuntimeError('下载链接重定向失败或超过限制')
        current = urljoin(current, location)
        if status in (301, 302, 303):
            method, json_body = 'GET', None
        # Never send authentication/cookies to a different redirect origin.
        if headers and urlparse(current).hostname != urlparse(url).hostname:
            headers = {k:v for k,v in headers.items() if k.lower() not in ('cookie','authorization')}
    raise RuntimeError('重定向失败')

# urllib resolves again while connecting and following redirects. Guard each
# actual resolution in this thread, including media/fragment requests in yt-dlp.
_guard = contextvars.ContextVar('public_http_only', default=False)
_resolver = socket.getaddrinfo
def _guarded_resolver(host, port, *args, **kwargs):
    records = _resolver(host, port, *args, **kwargs)
    if _guard.get() and (not records or any(not _public_ip(r[4][0]) for r in records)):
        raise UnsafeURL('连接目标不是公开地址')
    return records
socket.getaddrinfo = _guarded_resolver

class SecureUrllibRH(UrllibRH):
    RH_KEY = 'Urllib'
    def _send(self, request):
        public_addresses(request.url)
        token = _guard.set(True)
        try:
            return super()._send(request)
        finally:
            _guard.reset(token)

class SecureCurlCFFIRH(CurlCFFIRH):
    """Browser TLS with pinned public DNS and a checked redirect at every hop."""
    RH_KEY = 'CurlCFFI'

    def _create_instance(self, cookiejar=None):
        return requests.Session(cookies=cookiejar, trust_env=False)

    def _send(self, request):
        session = self._get_instance(
            cookiejar=self._get_cookiejar(request) if 'cookie' not in request.headers else None)
        current = canonical_url(request.url)
        headers = self._get_impersonate_headers(request)
        method, data = request.method, request.data
        visited = set()
        timeout = self._calculate_timeout(request)
        for hop in range(6):
            current = canonical_url(current)
            if current in visited:
                raise UnsafeURL('下载链接出现循环重定向')
            visited.add(current)
            host, port, ips = public_addresses(current)
            ips.sort(key=lambda ip: ':' in ip)
            pinned = ','.join(f'[{ip}]' if ':' in ip else ip for ip in ips)
            # Streaming duplicates this configured handle. libcurl never follows
            # redirects itself, so no new host can bypass the public DNS check.
            session.curl.setopt(CurlOpt.PROXY, b'')
            if ':' not in host:
                session.curl.setopt(CurlOpt.RESOLVE, [f'{host}:{port}:{pinned}'.encode()])
            try:
                raw = session.request(
                    method=method, url=current, headers=headers, data=data,
                    verify=self.verify, timeout=(timeout, timeout),
                    allow_redirects=False, stream=True,
                    impersonate=self._SUPPORTED_IMPERSONATE_TARGET_MAP.get(self._get_request_target(request)))
            except requests.errors.RequestsError as exc:
                raise TransportError(cause=exc) from exc
            response = CurlCFFIResponseAdapter(raw)
            if response.status not in (301, 302, 303, 307, 308):
                if not 200 <= response.status < 300:
                    raise HTTPError(response)
                return response
            location = response.headers.get('Location')
            if not location or hop == 5:
                raise HTTPError(response, redirect_loop=True)
            status = response.status
            response.close()
            target = canonical_url(urljoin(current, location))
            old, new = urlparse(current), urlparse(target)
            if (old.scheme, old.netloc) != (new.scheme, new.netloc):
                headers = {k:v for k,v in headers.items()
                           if k.lower() not in ('cookie', 'authorization', 'proxy-authorization')}
            if (status == 303 and method != 'HEAD') or (status in (301, 302) and method == 'POST'):
                method, data = 'GET', None
                headers = {k:v for k,v in headers.items()
                           if k.lower() not in ('content-type', 'content-length', 'transfer-encoding')}
            current = target

class SecureTikTokRH(SecureCurlCFFIRH):
    # TikTok has rejected newer default fingerprints (upstream issue #17604).
    # Restrict the advertised target too: extractor impersonate=True would
    # otherwise select the first available target instead of our default.
    _SUPPORTED_IMPERSONATE_TARGET_MAP = {
        target: value for target, value in CurlCFFIRH._SUPPORTED_IMPERSONATE_TARGET_MAP.items()
        if target.client == 'chrome' and target.version == '136'
    }

class SecureYoutubeDL(yt_dlp.YoutubeDL):
    def __init__(self,params=None,*args,**kwargs):
        params=dict(params or {})
        path=params.pop('cookiefile',None)
        platform=params.pop('orbit_platform','generic')
        self._orbit_platform = platform
        if platform in ('reddit', 'tiktok'):
            params['impersonate'] = ImpersonateTarget(
                client='chrome', version='136' if platform == 'tiktok' else None)
            params['http_headers'] = {k:v for k,v in params.get('http_headers', {}).items()
                                      if k.lower() != 'user-agent'}
        super().__init__(params,*args,**kwargs)
        if platform == 'reddit':
            from app.extractors.reddit_guest import RedditGuestIE
            self.add_info_extractor(RedditGuestIE(self))
        elif platform == 'tiktok':
            from app.extractors.tiktok_browser import TikTokBrowserIE
            self.add_info_extractor(TikTokBrowserIE(self))
        elif platform == 'bilibili':
            from app.extractors.bilibili_mirrors import BilibiliMirrorsIE
            self.add_info_extractor(BilibiliMirrorsIE(self))
        if path:
            self.__dict__['cookiejar']=scoped_cookiejar(path,platform)

    def save_cookies(self):
        # Supplied authentication files are read-only inputs. Concurrent jobs
        # must not overwrite the user's jar with separate guest updates.
        return None

    def dl(self, name, info, subtitle=False, test=False):
        if self._orbit_platform == 'bilibili' and not subtitle and not test:
            from yt_dlp.downloader import get_suitable_downloader
            from yt_dlp.downloader.http import HttpFD
            from app.extractors.bilibili_mirrors import OwnedHttpFD
            if get_suitable_downloader(info, self.params, to_stdout=(name == '-')) is HttpFD:
                downloader = OwnedHttpFD(self, self.params)
                for hook in self._progress_hooks:
                    downloader.add_progress_hook(hook)
                new_info = self._copy_infodict(info)
                if new_info.get('http_headers') is None:
                    new_info['http_headers'] = self._calc_headers(new_info)
                return downloader.download(name, new_info, subtitle)
        return super().dl(name, info, subtitle=subtitle, test=test)

    @functools.cached_property
    def _request_director(self):
        handlers = {'reddit': [SecureCurlCFFIRH], 'tiktok': [SecureTikTokRH]}.get(
            self._orbit_platform, [SecureUrllibRH])
        return self.build_request_director(handlers)

    def process_info(self, info):
        from yt_dlp.downloader import get_suitable_downloader
        from yt_dlp.downloader.external import ExternalFD
        downloader = get_suitable_downloader(info, self.params)
        if downloader and issubclass(downloader, ExternalFD):
            raise RuntimeError('此协议需要外部网络下载器，当前安全模式不支持')
        if self._orbit_platform == 'bilibili':
            from yt_dlp.utils import DownloadError
            from app.extractors.bilibili_mirrors import media_attempts, connection_failure
            budget = self.params.get('orbit_recovery')
            attempts = list(media_attempts(info))
            for index, attempt in enumerate(attempts):
                if budget:
                    budget.media_attempt()
                try:
                    result = super().process_info(attempt)
                except DownloadError as exc:
                    if index == len(attempts) - 1 or not connection_failure(exc):
                        raise
                    if budget:
                        from app.services.errors import classify
                        failure=classify(exc)
                        budget.last_failure=failure
                        if budget.attempts >= budget.max_attempts:
                            raise
                        budget.wait(failure, budget.attempts, 'switching_source')
                    continue
                info.clear()
                info.update(attempt)
                return result
        budget=self.params.get('orbit_recovery')
        if budget:
            budget.media_attempt()
        return super().process_info(info)
