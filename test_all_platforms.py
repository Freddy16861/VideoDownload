import asyncio
import os
import sys
from fastapi.testclient import TestClient

# Ensure UTF-8 output
sys.stdout.reconfigure(encoding='utf-8')

from app.main import app

client = TestClient(app)

def run_tests():
    print("=" * 60)
    print("Starting Comprehensive Universal Downloader Test Suite")
    print("=" * 60)

    # 1. Test System & Engine Status
    print("\n[1/5] Testing System Status & Engine Version...")
    ver_resp = client.get("/api/system/version")
    assert ver_resp.status_code == 200, f"Version endpoint failed: {ver_resp.status_code}"
    print(f"Engine status OK: {ver_resp.json()}")

    # 2. Test Bilibili (The user's reported video: BV1X9CZYPEmX)
    print("\n[2/5] Testing Bilibili (BV1X9CZYPEmX - 【4K60FPS】《天若有情》)...")
    bili_url = "https://www.bilibili.com/video/BV1X9CZYPEmX/?spm_id_from=333.337.search-card.all.click"
    parse_resp = client.post("/api/parse", json={"url": bili_url})
    assert parse_resp.status_code == 200, f"Bilibili parse failed: {parse_resp.text}"
    bili_data = parse_resp.json()
    print(f"  - Parsed Title: {bili_data.get('title')}")
    print(f"  - Platform: {bili_data.get('platform_name')}")
    print(f"  - Cover: {bili_data.get('cover')}")
    print(f"  - Available Formats: {len(bili_data.get('formats', []))}")
    assert bili_data.get("status") == "ok", "Bilibili status is not ok"
    assert len(bili_data.get("formats", [])) > 0, "No formats found for Bilibili"

    # Test /api/prepare for Bilibili 1080P
    print("  - Preparing Bilibili 1080P download...")
    prep_resp = client.post("/api/prepare", json={
        "url": bili_data.get("original_url"),
        "quality": "1080",
        "is_audio": False,
        "title": bili_data.get("title"),
        "platform": "bilibili"
    })
    assert prep_resp.status_code == 200, f"Bilibili prepare failed: {prep_resp.text}"
    prep_data = prep_resp.json()
    print(f"  - Prepared File: {prep_data.get('filename')}")
    print(f"  - Download URL: {prep_data.get('download_url')}")

    # Test fetching the prepared file
    dl_url = prep_data.get("download_url")
    file_resp = client.get(dl_url)
    assert file_resp.status_code == 200, f"File fetch failed: {file_resp.status_code}"
    assert file_resp.headers.get("content-type") == "video/mp4", "Wrong content-type for MP4"
    file_size = len(file_resp.content)
    print(f"  - Bilibili 1080P MP4 download verified! Size: {file_size / (1024*1024):.2f} MB")
    assert file_size > 1024 * 1024, "File size suspiciously small"

    # Test Bilibili MP3 extraction
    print("  - Preparing Bilibili Audio MP3 extraction...")
    prep_audio_resp = client.post("/api/prepare", json={
        "url": bili_data.get("original_url"),
        "quality": "audio",
        "is_audio": True,
        "title": bili_data.get("title"),
        "platform": "bilibili"
    })
    assert prep_audio_resp.status_code == 200, f"Bilibili audio prepare failed: {prep_audio_resp.text}"
    prep_audio_data = prep_audio_resp.json()
    audio_file_resp = client.get(prep_audio_data.get("download_url"))
    assert audio_file_resp.status_code == 200
    assert audio_file_resp.headers.get("content-type") == "audio/mpeg"
    audio_size = len(audio_file_resp.content)
    print(f"  - Bilibili MP3 Audio download verified! Size: {audio_size / (1024*1024):.2f} MB")

    # 3. Test YouTube
    print("\n[3/5] Testing YouTube (https://youtu.be/XlA4R6ai7IY)...")
    yt_url = "https://youtu.be/XlA4R6ai7IY"
    yt_parse = client.post("/api/parse", json={"url": yt_url})
    assert yt_parse.status_code == 200
    yt_data = yt_parse.json()
    print(f"  - Parsed Title: {yt_data.get('title')}")
    print(f"  - Formats: {len(yt_data.get('formats', []))}")
    assert yt_data.get("status") == "ok"

    print("  - Preparing YouTube 720P download...")
    yt_prep = client.post("/api/prepare", json={
        "url": yt_data.get("original_url"),
        "quality": "720",
        "is_audio": False,
        "title": yt_data.get("title"),
        "platform": "youtube"
    })
    assert yt_prep.status_code == 200
    yt_prep_data = yt_prep.json()
    yt_file_resp = client.get(yt_prep_data.get("download_url"))
    assert yt_file_resp.status_code == 200
    assert yt_file_resp.headers.get("content-type") == "video/mp4"
    yt_file_size = len(yt_file_resp.content)
    print(f"  - YouTube 720P MP4 download verified! Size: {yt_file_size / (1024*1024):.2f} MB")

    # 4. Test Platform Detection & Router
    print("\n[4/5] Testing Platform Detection across mainstream sites...")
    test_urls = [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube"),
        ("https://www.bilibili.com/video/BV117411r7R1", "bilibili"),
        ("https://v.douyin.com/iNNN123/", "douyin"),
        ("https://www.xiaohongshu.com/explore/648b123", "xiaohongshu"),
        ("https://twitter.com/NASA/status/123456", "twitter"),
        ("https://x.com/SpaceX/status/987654", "twitter"),
        ("https://www.tiktok.com/@user/video/123456789", "tiktok"),
        ("https://www.instagram.com/p/ABC123xyz/", "instagram"),
        ("https://weibo.com/123456/XYZ", "weibo"),
    ]
    for url, expected_key in test_urls:
        det = client.post("/api/detect", json={"url": url}).json()
        assert det.get("platform") == expected_key, f"Detection failed for {url}: got {det}"
        print(f"  - Detected {expected_key:12s}: {url[:45]}...")

    # 5. Test Cobalt Compatibility Endpoints
    print("\n[5/5] Testing Cobalt API compatibility (POST /)...")
    cobalt_resp = client.post("/", json={"url": "https://youtu.be/XlA4R6ai7IY"})
    assert cobalt_resp.status_code == 200
    cobalt_data = cobalt_resp.json()
    print(f"  - Cobalt format response: {cobalt_data.get('status')} -> {cobalt_data.get('filename')}")
    assert cobalt_data.get("status") in ("tunnel", "redirect")

    print("\n" + "=" * 60)
    print("ALL TESTS PASSED SUCCESSFULLY! Universal Downloader is 100% verified.")
    print("=" * 60)

if __name__ == "__main__":
    run_tests()
