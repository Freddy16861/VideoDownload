"""Keep TikTok's ambiguous status 10204 from becoming a false IP diagnosis."""
from yt_dlp.extractor.tiktok import TikTokIE as UpstreamTikTokIE
from yt_dlp.utils import ExtractorError


class TikTokBrowserIE(UpstreamTikTokIE):
    IE_NAME = 'TikTok'

    @classmethod
    def ie_key(cls):
        return UpstreamTikTokIE.ie_key()

    def _extract_web_data_and_status(self, url, video_id, fatal=True):
        data, status = super()._extract_web_data_and_status(url, video_id, fatal=fatal)
        if data and status == 0 and str(data.get('id')) != str(video_id):
            raise ExtractorError('TikTok 返回了其他视频的信息，未找到目标视频；请检查链接', expected=True)
        return data, status

    def _real_extract(self, url):
        try:
            return super()._real_extract(url)
        except ExtractorError as exc:
            # See upstream #16605: invalid/deleted URLs can return the same
            # application status as a region/IP restriction (HTTP itself is 200).
            if 'Your IP address is blocked from accessing this post' in str(exc):
                raise ExtractorError(
                    'TikTok 无法读取此视频（状态 10204）：链接可能已失效、内容已删除，'
                    '或受地区/网络限制。请确认完整链接能在浏览器中播放', expected=True) from exc
            raise
