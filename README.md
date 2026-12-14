# Freddeazy

**A self-hosted video downloader for YouTube, Bilibili, Douyin, Kuaishou, Xiaohongshu, TikTok, Instagram, X, Reddit and more, with one codebase for local use, a server web app and a Windows desktop app.**

[中文说明](README.zh-CN.md)

Paste one or more share links, pick video, MP3 or silent video, and set a maximum quality. Freddeazy shows real download progress, lets you cancel or retry, and saves the file with your naming rules. It is built on FastAPI and yt-dlp, with dedicated parsers for Chinese platforms. The web UI is its own implementation, inspired by Cobalt's settings and queue design.

## Three ways to run it

All three share the same parsing, download and web code in `app/`.

| Mode | How to start | Data folder |
| --- | --- | --- |
| Local | `python run.py` or double-click `启动.bat` | project folder |
| Server web app | `python run.py --mode server`, or Docker Compose | project folder; `/data` in the container |
| Windows desktop | unzip `Freddeazy-Windows-x64.zip` and run `Freddeazy.exe` | `%LOCALAPPDATA%/Freddeazy` |

Local and desktop modes listen on `127.0.0.1` only. Server mode requires an access key in `ORBIT_API_KEY`; users sign in at `/login`, and scripts can send `X-API-Key`. Use `FREDDEAZY_DATA_DIR` or `--data-dir` to move cookies and temporary files. See [run modes](docs/RUN_MODES.md) and [distribution](docs/DISTRIBUTION.md).

## Quick start

Requires Python 3.12, FFmpeg and ffprobe on `PATH`, and Node.js 20+.

```bash
python -m pip install -r requirements.txt
python run.py
```

It opens http://127.0.0.1:8000, or the next free port.

## Features

- **Modes:** video, MP3 audio or silent video, with a quality cap that never silently returns higher quality.
- **Queue:** several links at once, processed in order, with progress, cancel, retry and auto-save.
- **File names:** custom names with optional platform and date prefixes.
- **UI:** light, dark or system theme. English (default), Simplified Chinese, Japanese, Korean, Spanish, French, German and Arabic (right-to-left).
- **Cookies (optional):** Netscape cookie files in `cookies/`, for example `douyin.txt`. They are only sent to their own domain, and browser accounts are never read.
- **Limits:** 512 MiB per file and a 2 GiB temp budget by default (`MAX_DOWNLOAD_BYTES`, `MAX_TEMP_BYTES`), at most two native downloads at once, and timeouts on downloads and transcoding.

## Platform status

YouTube, Bilibili, Instagram, X, Douyin, Kuaishou, TikTok and Reddit have passed full download tests on public samples. One public Xiaohongshu video passed; its image posts and Live Photos are not yet tested. Other sites work as far as yt-dlp supports them. A passing sample does not guarantee every link or long-term stability, because platforms change.

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py" -q
node --test tests/test_website.cjs
python scripts/verify_modes.py
```

`verify_modes.py` checks all three entry points, the web login and the desktop build. Real download tests need network access to the target platforms. Older acceptance, audit and diagnosis records are in [docs/reports/](docs/reports/).

## Project layout

```text
app/        FastAPI app, parsers, download manager and web UI
desktop/    Windows desktop launcher and PyInstaller spec
website/    standalone static landing page
docs/       run modes, distribution, logging and reliability notes
tests/      unit, website and acceptance tests
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design.

## Responsible use

Only download content you own or have permission to save, and follow each platform's terms.

## License

This project's own code is [MIT](LICENSE). Bundled third-party components such as yt-dlp, FFmpeg, Python and Node.js keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [licenses/](licenses/).
