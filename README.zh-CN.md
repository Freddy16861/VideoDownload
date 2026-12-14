# Freddeazy

[English](README.md)

同一套代码支持本机运行、服务器网页和 Windows 桌面打包，采用 FastAPI、yt-dlp 和国内平台专用解析器。前端为项目自写页面，没有接入 Cobalt 官方前后端或 Douyin_TikTok_Download_API 微服务。

## 启动入口

启动后浏览器直接打开下载页 `/`。原项目总览页面不再作为入口，下载页也不再显示返回总览的链接；如需查看三种模式和桌面包，可手动访问 `/overview`。总览不会自动部署服务器或启动已下载的 EXE。

## 三种运行方式

三种模式共用 `app/` 的解析、下载和网页，不需要切换 Git 分支。

| 使用方式 | 入口 | 默认数据目录 |
| --- | --- | --- |
| 本机日常使用 | 双击 `启动.bat` 或 `python run.py` | 项目目录 |
| 服务器网页 | `python run.py --mode server` 或 Docker Compose | 源码默认项目目录；容器 `/data` |
| 桌面软件 | 完整解压 `dist/Freddeazy-Windows-x64.zip`，运行 `Freddeazy.exe` | `%LOCALAPPDATA%/Freddeazy` |

本机和桌面默认仅监听 `127.0.0.1`；服务器模式不打开浏览器，需设置访问密钥，网页通过登录使用。三种模式均可通过 `FREDDEAZY_DATA_DIR` 或 `--data-dir` 指定 Cookie 和临时下载数据的位置。

详细启动、部署、数据迁移和维护方式见 [三种模式说明](docs/RUN_MODES.md)，桌面构建和静态软件下载页见 [发行说明](docs/DISTRIBUTION.md)。`website/` 是独立静态展示页，实际在线下载服务由服务器模式提供。

共用功能只改一处；服务器重新部署、桌面重新打包后才会更新。Git 分支和 worktree 用于临时开发，不作为三种模式的长期维护副本。

## B站下载修复

2026-10-17：补上官方备用媒体节点回退和有界分段下载，排查及原链接验证见 [BILIBILI_DOWNLOAD_FIX.md](docs/reports/BILIBILI_DOWNLOAD_FIX.md)。

## 当前状态

2026-10-16：已统一三种运行入口，100 项 Python 回归和 4 项官网测试通过；实际下载、网页登录及新桌面包验收见 [统一模式验收](docs/MODE_VALIDATION.md)。以下为此前平台样本记录。

2026-10-12：53 项后端回归测试通过。YouTube、B站、Instagram、X 的此前公开样本通过完整 HTTP 下载；本轮抖音、快手的视频、MP3、静音与网页实际下载入口均通过。快手公开图集的 4 张图片也通过完整下载及图像检查。样本通过不代表所有链接或长期稳定性已验证。

抖音已接入公开移动端详情接口及主备回退，快手已接入移动分享页、桌面页回退与精确作品匹配。小红书已修正浏览器请求配置，1 个无 Cookie 公开视频通过解析与完整 HTTP 下载（1280×720、91.4 秒，含音轨）；图集、LivePhoto 和其他链接尚未验收。其他网站由 yt-dlp 尽力解析，未逐个平台验收。

验收证据见 [BACKEND_DELIVERY.md](docs/reports/BACKEND_DELIVERY.md)、[ACCEPTANCE_XHS.json](docs/reports/ACCEPTANCE_XHS.json)、[ACCEPTANCE_DOMESTIC_VIDEO.json](docs/reports/ACCEPTANCE_DOMESTIC_VIDEO.json)、[ACCEPTANCE_DOMESTIC.json](docs/reports/ACCEPTANCE_DOMESTIC.json) 及此前四平台的 [ACCEPTANCE_HTTP.json](docs/reports/ACCEPTANCE_HTTP.json)。旧诊断记录不代表最新状态。

## 前端操作

页面提供视频、MP3 音频、静音视频三种模式，画质上限与实际可用画质分开显示。多个分享链接可分行粘贴，任务按顺序处理；支持真实下载进度、取消、重试、完成后自动保存或手动保存。可自定义文件名，设置平台/日期前缀，切换浅色/深色/系统主题，记住画质及保存偏好。偏好存于浏览器，任务列表仅保留在当前页面。

功能参考本地 Cobalt 的设置及队列设计，页面为独立实现；字幕、多音轨语言选择及浏览器本地转码尚未实现。前端验收见 docs/reports/ACCEPTANCE_FRONTEND.json；小红书 MP3/静音输出的实际轨道检查见 docs/reports/ACCEPTANCE_XHS_FRONTEND_MODES.json。

## 界面语言

网页界面（下载页、项目总览、登录页）支持 English（默认）、简体中文、日本語、한국어、Español、Français、Deutsch、العربية（从右到左整页镜像）。右上角的语言下拉框切换后立即生效，不刷新页面、不丢失解析结果和下载队列；选择保存在浏览器 `localStorage` 的 `freddeazy.lang`，三个页面共用。

文案在 `app/static/i18n/locales/<语言代码>.js`，以 `en.js` 为基准；`core.js` 提供 `I18N.t()`。HTML 用 `data-i18n` / `data-i18n-title` / `data-i18n-aria` / `data-i18n-placeholder`，脚本里的动态文字调用 `I18N.t(key)` 并在 `I18N.onLanguageChange` 里重绘。新增语言：复制 `en.js` 翻译，在 `core.js` 的 `LANGUAGES` 登记，并在三个页面补一行 `<script>`，然后运行：

```powershell
node <web-ui-i18n 技能目录>/scripts/check-locales.mjs app/static/i18n/locales
```

后端错误仍返回稳定的 `code` 和中文 `message`（供非网页客户端使用），网页按 `code` 翻译：下载错误见 `app/services/errors.py` 的 `ERRORS`，请求级错误见同文件的 `API_ERRORS`，对应语言表键为 `errcode.<code>.message/.action`。新增错误码时需同步补全各语言表。控制台与诊断输出不翻译。浏览器验收脚本会预置简体中文以保持原有断言。

## 本机启动

需要 Python 3.12、PATH 中的 FFmpeg / ffprobe 和 Node.js 20 或以上。当前环境已验证这些依赖。

```powershell
python -m pip install -r requirements.txt
python run.py
```

默认地址 http://127.0.0.1:8000；被占用时启动器寻找空闲端口，以启动输出为准。旧进程需要关闭后重启才能加载新代码，不按端口强制结束其他进程。

默认仅允许本机访问。服务器模式必须设置 `ORBIT_API_KEY`，网页在 `/login` 输入访问密钥；脚本客户端也可通过 `X-API-Key` 发送。服务器入口与容器配置共用同一个应用；本机测试不等同于公网或 Docker 实际部署验收。

## 下载行为

- 单文件默认上限 512 MiB，临时目录预算 2 GiB，可用 MAX_DOWNLOAD_BYTES、MAX_TEMP_BYTES 调整。
- 原始直链按块中继；音画合并、MP3 和静音使用受控临时文件，成功前校验输出。不是全流程零磁盘。
- 原生下载最多两个任务，代理最多三个请求。磁盘预留不足会提前拒绝，实际并发数可能更少。
- 原生任务限时 600 秒，转码限时 180 秒。取消会结束该任务拥有的下载进程。
- 清理保护下载和读取中的文件，过期缓存自动清理；完成后请及时保存。
- 画质为上限；没有符合上限的资源会失败，不会悄悄返回更高画质。

可选 Netscape Cookie 文件放在 cookies/，例如 douyin.txt、xiaohongshu.txt、kuaishou.txt。只读取显式配置文件并按目标域名发送，不自动读取浏览器账号。有效 Cookie 也不保证平台放行。

## 验证与维护

```powershell
python -m unittest discover -s tests -p "test_*.py" -q
node --test tests/test_website.cjs
python scripts/verify_modes.py
python tests/acceptance_http.py
python tests/acceptance_domestic_video.py
python tests/domestic_acceptance_http.py
```

`verify_modes.py` 检查三种入口、网页登录和新构建的桌面包，完整下载 TikTok、Reddit 样本，报告保存在 `validation_modes/report.json`。先构建桌面包，或传 `--skip-frozen` 仅检查源码入口。`acceptance_http.py` 的独立历史样本报告保存在 docs/reports/ACCEPTANCE_HTTP.json。真实下载验证需要可访问目标平台的网络。

/api/jobs 支持创建、查询及取消任务。Cobalt 风格接口仅是部分适配，未完成官方客户端兼容验收。运行期间不自动升级依赖，停服升级后应重新验证。旧 audit_checks.py 等探针针对旧接口，不能代替当前测试。

## 项目维护入口

当前架构：[架构文档](ARCHITECTURE.md)；日志与交接：[运行日志说明](docs/RUNTIME_LOGGING.md)；AI 按需维护规则：[AGENTS.md](AGENTS.md)。跨会话任务使用本地 Beads，运行日志自动写入并轮换。

旧的验收、审计和诊断记录都在 [docs/reports/](docs/reports/)。

## 许可

本项目自己的代码使用 [MIT](LICENSE)。打包的第三方组件（yt-dlp、FFmpeg、Python、Node.js 等）各有许可，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 [licenses/](licenses/)。
