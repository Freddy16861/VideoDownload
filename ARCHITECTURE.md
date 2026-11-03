# VideoDownload / Freddeazy 当前架构

本轮核对：2026-10-18。入口、职责或数据流变化时更新；历史验收报告保留其原有时间和适用范围。

## 入口与运行模式

`启动.bat` / `run.py` → `app.launcher.main` → FastAPI `app.main:app`。
本机、服务器、Windows 桌面共用 `app/`；桌面入口及打包配置在 `desktop/`。
`website/` 是独立静态介绍/下载页，不执行解析或下载。`cobalt/` 和 `Douyin_TikTok_Download_API/` 是本地参考副本，不是当前服务依赖。

## 请求和数据流

浏览器 `app/static/` → 访问控制 `app/access.py` → API `app/main.py` →
`app/extractors/router.py` 选择平台解析器 → `app/services/` 下载任务、媒体中继、工作进程和 FFmpeg 转码 → 浏览器保存文件。
前端界面多语言在 `app/static/i18n/`（`core.js` + `locales/*.js`），纯前端、语言选择存浏览器 `localStorage`；后端错误以稳定 `code` 返回（`app/services/errors.py`），网页按 `errcode.*` 键翻译，中文 `message` 仅作兜底。
抖音（`douyin_engine.py`）依次尝试移动 Feed、分享页、yt-dlp，最后由 `douyin_browser.py` 用 Playwright 隐藏启动用户本机的 Edge/Chrome（不打包浏览器、临时配置、不读取用户浏览器会话），截取作品页自身的 `aweme/detail` 响应；结果在临时目录缓存 10 分钟（`douyin-detail-<id>.json`），下载工作进程直接复用，避免紧接着第二次打开页面触发风控。无可用浏览器时返回 `douyin_cookie`，界面提示如何导出 `cookies/douyin.txt` 及数据目录路径。
任务 API 支持查询、取消；下载限额、并发、超时和清理规则参见 README。
失败由 `app/diagnostics.py` 写本地脱敏错误报告，`app/diagnostic_api.py` 提供受控查看入口。

## 存储与依赖

`app/runtime.py` 统一资源目录和数据目录：源码默认项目根目录；桌面默认 `%LOCALAPPDATA%/Freddeazy`；可通过 `FREDDEAZY_DATA_DIR` 或 `--data-dir` 覆盖。
Cookie、临时下载、错误报告及运行日志位于数据目录，均不是源代码。
主要依赖为 Python/FastAPI/Uvicorn、yt-dlp、FFmpeg/ffprobe、Node.js、Playwright（仅驱动本机 Edge/Chrome）；版本约束以 requirements 和发行配置为准。
服务器访问密钥使用环境配置，禁止写入文档或日志。

## 运维与验证

- 启动/迁移：`docs/RUN_MODES.md`；发行：`docs/DISTRIBUTION.md`。
- 日志：`docs/RUNTIME_LOGGING.md`；错误报告：`docs/LOCAL_ERROR_REPORTS.md`。
- 回归：`python -m unittest discover -s tests -p "test_*.py" -q`；静态介绍页：`node --test tests/test_website.cjs`。
- 本地 Beads 跟踪跨会话任务；Git 跟踪源码。当前源码的修改不会自动更新已打包 EXE、已部署服务器或历史验收证据。
