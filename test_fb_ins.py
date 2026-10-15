import sys
from fastapi.testclient import TestClient

sys.stdout.reconfigure(encoding='utf-8')

from app.main import app

client = TestClient(app)

def test_fb_and_ins():
    print("=" * 60)
    print("Testing Facebook & Instagram Integration")
    print("=" * 60)

    # 1. Test Facebook
    print("\n[1/3] Testing Facebook Video Parsing & Download...")
    fb_url = "https://www.facebook.com/watch/?v=10153231379946729"
    fb_parse = client.post("/api/parse", json={"url": fb_url})
    assert fb_parse.status_code == 200, f"FB parse failed: {fb_parse.text}"
    fb_data = fb_parse.json()
    print(f"  - FB Title: {fb_data.get('title')}")
    print(f"  - FB Platform: {fb_data.get('platform_name')}")
    print(f"  - FB Formats ({len(fb_data.get('formats', []))}):")
    for f in fb_data.get("formats", []):
        print(f"      * {f['id']}: {f['label']} (quality: {f.get('quality')})")
    assert fb_data.get("status") == "ok"
    assert len(fb_data.get("formats", [])) >= 2, "Expected at least HD/SD and audio formats for Facebook"

    # Test Facebook HD download
    print("  - Preparing Facebook HD Video download...")
    prep_fb = client.post("/api/prepare", json={
        "url": fb_data.get("original_url"),
        "quality": "1080",
        "is_audio": False,
        "title": fb_data.get("title"),
        "platform": "facebook"
    })
    assert prep_fb.status_code == 200, f"FB prepare failed: {prep_fb.text}"
    prep_fb_data = prep_fb.json()
    fb_file_resp = client.get(prep_fb_data.get("download_url"))
    assert fb_file_resp.status_code == 200
    assert fb_file_resp.headers.get("content-type") == "video/mp4"
    print(f"  - Facebook HD MP4 Download OK! Size: {len(fb_file_resp.content) / (1024*1024):.2f} MB")

    # 2. Test Instagram Reel
    print("\n[2/3] Testing Instagram Reel Parsing & Download...")
    ig_url = "https://www.instagram.com/reel/Chunk8-jurw/"
    ig_parse = client.post("/api/parse", json={"url": ig_url})
    assert ig_parse.status_code == 200, f"Instagram parse failed: {ig_parse.text}"
    ig_data = ig_parse.json()
    print(f"  - IG Title: {ig_data.get('title')}")
    print(f"  - IG Platform: {ig_data.get('platform_name')}")
    print(f"  - IG Formats ({len(ig_data.get('formats', []))}):")
    for f in ig_data.get("formats", []):
        print(f"      * {f['id']}: {f['label']}")
    assert ig_data.get("status") == "ok"
    assert len(ig_data.get("formats", [])) > 0, "No formats found for Instagram"

    print("  - Preparing Instagram Reel MP4 download...")
    prep_ig = client.post("/api/prepare", json={
        "url": ig_data.get("original_url"),
        "quality": "1080",
        "is_audio": False,
        "title": ig_data.get("title"),
        "platform": "instagram"
    })
    assert prep_ig.status_code == 200, f"IG prepare failed: {prep_ig.text}"
    prep_ig_data = prep_ig.json()
    ig_file_resp = client.get(prep_ig_data.get("download_url"))
    assert ig_file_resp.status_code == 200
    assert ig_file_resp.headers.get("content-type") == "video/mp4"
    print(f"  - Instagram Reel MP4 Download OK! Size: {len(ig_file_resp.content) / (1024*1024):.2f} MB")

    # 3. Test Instagram Carousel / Multi-item post
    print("\n[3/3] Testing Instagram Multi-Item / Carousel Post...")
    ig_carousel_url = "https://www.instagram.com/p/BQ0eAlwhDrw/"
    ig_c_parse = client.post("/api/parse", json={"url": ig_carousel_url})
    assert ig_c_parse.status_code == 200
    ig_c_data = ig_c_parse.json()
    print(f"  - IG Carousel Title: {ig_c_data.get('title')}")
    print(f"  - Gallery Items: {len(ig_c_data.get('gallery', []))}")
    assert len(ig_c_data.get("gallery", [])) >= 1, "Carousel should return gallery items"
    for idx, item in enumerate(ig_c_data.get("gallery", [])):
        print(f"      * [{item.get('type')}] Item {idx+1}: {item.get('filename')}")

    print("\n" + "=" * 60)
    print("ALL FACEBOOK & INSTAGRAM TESTS PASSED SUCCESSFULLY!")
    print("=" * 60)

if __name__ == "__main__":
    test_fb_and_ins()
