"""Stable public errors. Upstream text is evidence for classification, never UI output."""
import errno
import re
import subprocess
import time
from email.utils import parsedate_to_datetime

# message, action, retryable, HTTP status
ERRORS = {
    'network': ('下载连接中断或暂时无法连接', '检查网络后重试', True, 502),
    'rate_limited': ('平台暂时限制请求频率', '稍候再试，避免连续提交', True, 429),
    'source_expired': ('媒体地址已失效', '重新解析原作品链接后下载', True, 502),
    'access_denied': ('平台拒绝访问此内容', '确认作品可访问；需要登录时检查平台 Cookie', False, 403),
    'login_required': ('此内容需要登录或访问权限', '检查平台账号权限及 Cookie 有效期', False, 403),
    'douyin_cookie': ('抖音需要 Edge/Chrome 浏览器或 Cookie 才能读取作品',
                      '安装 Edge 或 Chrome 后重试；或在电脑浏览器打开 douyin.com 刷几个视频，'
                      '用“Get cookies.txt LOCALLY”扩展导出 Cookie，保存为 douyin.txt 放入 {path} 后重试', False, 403),
    'unavailable': ('作品不存在或当前不可用', '在原平台确认作品状态', False, 404),
    'quality_unavailable': ('源视频没有所选画质', '重新解析并选择实际可用画质', False, 422),
    'storage': ('临时存储空间不足或文件无法写入', '释放磁盘空间并检查目录权限后重试', False, 507),
    'size_limit': ('文件超过下载大小限制', '选择较低画质或调整下载限制', False, 413),
    'timeout': ('下载或处理超过时间限制', '检查网络，或选择较低画质后重试', True, 504),
    'cancelled': ('下载已取消', '需要时可重新下载', False, 409),
    'unsafe_url': ('链接未通过公开地址安全检查', '使用原平台的公开 HTTP/HTTPS 链接', False, 403),
    'dependency': ('运行所需工具缺失', '检查 FFmpeg、ffprobe 和 Node 安装或更换完整桌面包', False, 503),
    'integrity': ('媒体文件不完整或内容校验失败', '重新下载；再次失败时复制诊断信息', False, 502),
    'processing': ('音视频处理失败', '尝试原视频模式；再次失败时复制诊断信息', False, 502),
    'busy': ('下载任务繁忙', '等待已有任务结束后重试', True, 429),
    'file_expired': ('已准备的文件已过期', '重新下载以生成文件', True, 410),
    'invalid_input': ('链接或下载内容不受支持', '使用单条作品的有效分享链接；图集请逐项保存图片', False, 422),
    'unknown': ('下载任务失败', '重试；再次失败时复制诊断信息', False, 500),
}
PHASES = {'waiting','extracting','downloading','processing','validating','transfer'}

# Request-level errors (auth, routing, validation). The text is a fallback for
# non-browser clients; the web UI translates by `code`.
API_ERRORS = {
    'cross_site': ('不允许跨站请求', 403),
    'no_server_key': ('服务器未配置访问密钥', 503),
    'auth_required': ('请登录或提供有效的 API Key', 401),
    'local_only': ('默认仅允许本机使用；远程访问需配置 ORBIT_API_KEY', 403),
    'bad_key': ('访问密钥不正确', 401),
    'blocked_address': ('禁止访问本地、内部或无效地址', 403),
    'job_missing': ('任务不存在或已过期', 404),
    'bad_media_id': ('无效的媒体文件标识', 404),
    'bad_media_path': ('无效的媒体文件路径', 404),
    'package_missing': ('请在本机主项目中构建桌面包后下载', 404),
    'engine_upgrade': ('请在停止服务后升级 yt-dlp，再重新启动；运行中不自动修改引擎', 409),
}

def api_error(code):
    """Structured `detail` with the same shape as DownloadFailure.public()."""
    return dict(code=code, phase='waiting', message=API_ERRORS[code][0], action='', retryable=False)

class DownloadFailure(RuntimeError):
    def __init__(self, code='unknown', phase='downloading'):
        self.code = code if code in ERRORS else 'unknown'
        self.phase = phase if phase in PHASES else 'downloading'
        self.retry_after = None
        super().__init__(ERRORS[self.code][0])

    def public(self):
        message, action, retryable, _ = ERRORS[self.code]
        result = dict(code=self.code, phase=self.phase, message=message,
                      action=action, retryable=retryable)
        if self.code == 'douyin_cookie':
            result['vars'] = {'path': _cookie_folder()}
            result['action'] = action.format(**result['vars'])
        if getattr(self, 'report_id', None):
            result['report_id'] = self.report_id
        return result

    @property
    def http_status(self):
        return ERRORS[self.code][3]

    @classmethod
    def from_public(cls, value):
        failure = cls(value.get('code'), value.get('phase'))
        failure.report_id = value.get('report_id')
        return failure

def _cookie_folder():
    import os
    from app.config import COOKIES_DIR
    # Server users cannot reach the host filesystem; do not reveal its layout.
    return 'cookies' if os.environ.get('FREDDEAZY_MODE') == 'server' else str(COOKIES_DIR)

def classify(error, phase='downloading'):
    if isinstance(error, DownloadFailure):
        return error
    chain, seen = [], set()
    current = error
    while isinstance(current, BaseException) and id(current) not in seen:
        seen.add(id(current)); chain.append(current)
        current = current.__cause__ or current.__context__
    # yt-dlp stores its original exception separately.
    for item in list(chain):
        info = getattr(item, 'exc_info', None)
        if isinstance(info, tuple) and len(info)>1 and isinstance(info[1], BaseException):
            chain.append(info[1])
    for item in chain:
        if isinstance(item,DownloadFailure):return item
    text = str(error).lower()
    statuses = [getattr(x, 'status', None) or getattr(x, 'code', None) for x in chain]
    if any(type(x).__name__ == 'UnsafeURL' for x in chain) or 'private destination' in text or 'private or invalid' in text:
        code = 'unsafe_url'
    elif any(isinstance(x, OSError) and x.errno in (errno.ENOSPC,errno.EACCES,errno.EROFS) for x in chain) or any(x in text for x in ('存储','磁盘','no space left','permission denied')):
        code = 'storage'
    elif any(x in text for x in ('取消','cancelled','canceled')):
        code = 'cancelled'
    elif any(isinstance(x, FileNotFoundError) for x in chain) or any(x in text for x in ('ffmpeg not found','ffprobe not found','node not found')):
        code = 'dependency'
    elif any(x in text for x in ('画质','requested format is not available')):
        code = 'quality_unavailable'
    elif any(x in text for x in ('超过大小','文件过大','max-filesize')):
        code = 'size_limit'
    elif phase == 'validating' or any(x in text for x in ('不完整','未生成完整','未生成有效','不含视频轨','静音处理未完成','未生成正确的 mp3')):
        code = 'integrity'
    elif phase=='processing' or any(x in text for x in ('postprocessing','转码失败','封装失败')):
        code = 'processing'
    elif '抖音需要 cookie' in text:
        code = 'douyin_cookie'
    elif '作品不存在' in text:
        code = 'unavailable'
    elif any(x in text for x in ('sign in','login required','需要登录','private video','members-only','cookie 文件')):
        code = 'login_required'
    elif any(x in text for x in ('平台拒绝','平台限制访问','反爬拦截','作品已限制访问','可能需要 cookie')):
        code = 'access_denied'
    elif any(x in text for x in ('无效链接','有效的视频网页链接','图集，请逐项','单条视频的分享')):
        code = 'invalid_input'
    elif 429 in statuses or re.search(r'(?:http(?: error)?[: ]+|status[: =]+)429\b',text):
        code = 'rate_limited'
    elif 410 in statuses or 'url has expired' in text or 'signature has expired' in text or re.search(r'http(?: error)?[: ]+410\b',text):
        code = 'source_expired'
    elif 403 in statuses or re.search(r'http(?: error)?[: ]+403\b',text):
        code = 'access_denied'
    elif 404 in statuses or re.search(r'http(?: error)?[: ]+404\b',text):
        code = 'unavailable'
    elif any(isinstance(x, subprocess.TimeoutExpired) for x in chain) or '超过时间限制' in text:
        code = 'timeout'
    elif any(isinstance(x,(TimeoutError,ConnectionError)) for x in chain) or any(type(x).__name__ in ('TransportError','ReadTimeout','ConnectionError') for x in chain) or any(x in text for x in ('remote end closed','connection reset','connection aborted','timed out','bytes read','did not get any data','网络请求失败','response ended before','response exceeded','range response','media source changed')) or any(isinstance(s,int) and 500<=s<=599 for s in statuses) or re.search(r'http(?: error)?[: ]+5[0-9]{2}\b',text):
        code = 'network'
    elif '繁忙' in text or '任务记录已满' in text:
        code = 'busy'
    else:
        code = 'unknown'
    failure=DownloadFailure(code,phase)
    if code=='rate_limited':
        for item in chain:
            response=getattr(item,'response',None)
            headers=getattr(response,'headers',None) or getattr(item,'headers',{}) or {}
            value=headers.get('Retry-After')
            if value:
                try:
                    failure.retry_after=max(0,float(value))
                except (TypeError,ValueError):
                    try: failure.retry_after=max(0,parsedate_to_datetime(value).timestamp()-time.time())
                    except (TypeError,ValueError,OverflowError): pass
                break
    return failure
