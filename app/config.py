import os
from pathlib import Path

from app.runtime import resource_root, data_root

BASE_DIR = resource_root()
DATA_DIR = data_root()
STATIC_DIR = BASE_DIR / "app" / "static"
COOKIES_DIR = DATA_DIR / "cookies"
COOKIES_DIR.mkdir(parents=True, exist_ok=True)

# Server Config
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

# Upstream Proxy Config (optional, for overseas sites if running in China mainland, e.g. http://127.0.0.1:7890)
HTTP_PROXY = os.getenv("HTTP_PROXY", "")
HTTPS_PROXY = os.getenv("HTTPS_PROXY", "")

# Default User-Agent for scrapers
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)

# Optional cookie files: looks for youtube.txt, bilibili.txt, douyin.txt in cookies/
COOKIE_FILES = {
    "youtube": COOKIES_DIR / "youtube.txt",
    "bilibili": COOKIES_DIR / "bilibili.txt",
    "douyin": COOKIES_DIR / "douyin.txt",
    "xiaohongshu": COOKIES_DIR / "xiaohongshu.txt",
    "kuaishou": COOKIES_DIR / "kuaishou.txt",
    "instagram": COOKIES_DIR / "instagram.txt",
    "twitter": COOKIES_DIR / "twitter.txt",
    "tiktok": COOKIES_DIR / "tiktok.txt",
    "facebook": COOKIES_DIR / "facebook.txt",
}
if os.getenv('FREDDEAZY_MODE') == 'server' and os.getenv('FREDDEAZY_PUBLIC') == '1' and os.getenv('FREDDEAZY_PUBLIC_COOKIES', '0') != '1':
    # Public visitors must not inherit access to the operator's private accounts.
    COOKIE_FILES = {}
