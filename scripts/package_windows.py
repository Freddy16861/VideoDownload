"""Refresh notices and package the existing build without rebuilding executables."""
import hashlib
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    bundle = ROOT / "dist" / "Freddeazy"
    if not (bundle / "Freddeazy.exe").is_file():
        raise RuntimeError("Build Freddeazy.exe first")
    internal = bundle / "_internal"
    shutil.copytree(ROOT / "licenses", internal / "licenses", dirs_exist_ok=True)
    shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", internal / "THIRD_PARTY_NOTICES.md")
    shutil.copy2(ROOT / "desktop" / "README-Windows.txt", bundle / "README-Windows.txt")
    shutil.copy2(ROOT / "docs" / "DISTRIBUTION.md", bundle / "DISTRIBUTION.md")
    files = sorted(path for path in bundle.rglob("*") if path.is_file())
    forbidden = {"cookies", "temp_downloads", ".git", ".beads", ".serena", "validation_http"}
    for path in files:
        relative = path.relative_to(bundle)
        if any(part.lower() in forbidden for part in relative.parts[:-1]) or path.name.startswith(".env"):
            raise RuntimeError("Private runtime data found in package: " + str(relative))
    archive = ROOT / "dist" / "Freddeazy-Windows-x64.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as target:
        for path in files:
            target.write(path, path.relative_to(bundle.parent))
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(digest + "  " + archive.name + "\n", encoding="ascii")
    print("Portable ZIP: " + str(archive))
    print("SHA256: " + digest)


if __name__ == "__main__":
    main()
