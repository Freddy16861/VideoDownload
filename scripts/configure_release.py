"""Publish metadata only; this never uploads or publishes an artifact."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlparse


def release_metadata(url, artifact, version):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("软件包地址必须是不含凭据的 HTTPS 地址")
    if not re.fullmatch(r"\d+(?:\.\d+)*(?:[-.][a-zA-Z0-9.]+)?", version):
        raise ValueError("版本号无效")
    digest = hashlib.sha256()
    size = 0
    with Path(artifact).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    if not size:
        raise ValueError("软件包为空")
    return {"version": version, "published": True,
            "windows": {"url": url, "bytes": size, "sha256": digest.hexdigest()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--artifact", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "website" / "release.json")
    args = parser.parse_args()
    metadata = release_metadata(args.url, args.artifact, args.version)
    args.output.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("已写入发布信息：" + str(args.output))


if __name__ == "__main__":
    main()
