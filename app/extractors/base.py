from pydantic import BaseModel
from typing import List, Optional

class StreamFormat(BaseModel):
    id: str                          # e.g. "1080p", "720p", "audio_best"
    label: str                       # e.g. "1080P 高清 (MP4)", "MP3 音频"
    ext: str = "mp4"                 # mp4, m4a, mp3, etc.
    quality: Optional[str] = None    # 1080, 720, audio, etc.
    filesize: Optional[int] = None   # in bytes
    width: Optional[int] = None
    height: Optional[int] = None
    bitrate: Optional[int] = None
    direct_url: str                  # stream/download target URL
    download_url: Optional[str] = None # final trigger download URL
    is_audio_only: bool = False
    need_proxy: bool = True          # whether to route via our streaming proxy

class GalleryItem(BaseModel):
    type: str = "photo"              # photo, video
    url: str
    thumb: Optional[str] = None
    filename: Optional[str] = None

class ParsedResult(BaseModel):
    status: str = "ok"               # "ok" or "error"
    platform: str                    # youtube, bilibili, douyin, tiktok, xiaohongshu, etc.
    platform_name: str               # "YouTube", "哔哩哔哩", "抖音", etc.
    title: str = ""
    author: Optional[str] = None
    avatar: Optional[str] = None
    cover: Optional[str] = None
    duration: Optional[int | float] = None   # in seconds
    formats: List[StreamFormat] = [] # available video/audio options
    gallery: List[GalleryItem] = []  # if note has multiple pictures/slides
    default_download_url: Optional[str] = None
    default_filename: str = "video.mp4"
    original_url: Optional[str] = None
    error: Optional[str] = None
    error_info: Optional[dict] = None
