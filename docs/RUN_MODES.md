# 一套代码，三种运行方式

`main` 中的 `app/` 是唯一下载核心：平台解析、安全请求、任务队列、转码和网页由三种模式共同使用。`app/launcher.py` 统一启动，`app/runtime.py` 统一资源和数据路径。`desktop/` 负责把应用和依赖工具打包，`website/` 只负责展示和提供软件下载链接。

## 项目总览

程序启动后直接打开下载页 `/`，服务器模式登录后也进入下载页。总览 `/overview` 不再是入口，只能手动访问；它展示当前模式、本机下载入口、服务器地址和桌面包入口。服务器地址可在总览中保存（仅保存在当前浏览器），或通过进程环境 `FREDDEAZY_SERVER_URL` 预设。地址已配置不代表已部署或连接成功。

本机总览会提供当前项目已构建的 ZIP；桌面总览可进入当前桌面下载界面。服务器总览不会分发本机文件。浏览器链接只能导航，桌面包仍需解压运行，服务器仍需先部署。

## 本机日常使用

```powershell
python -m pip install -r requirements.txt
python run.py
```

也可继续双击原来的 `启动.bat` 或 `start.bat`。需要 Python 3.12、FFmpeg、ffprobe 和 Node.js 20+。默认只监听本机，优先用 8000 端口，被占用时自动寻找后续端口。只有服务已响应才打开浏览器。关闭控制台退出。

```powershell
python run.py --no-browser --port 8765
python run.py --diagnostics
```

显式指定端口时，冲突会报错，不会悄悄改端口。本机模式忽略服务器 `HOST`、`PORT` 环境变量；远程监听须明确选择服务器模式。

## 服务器网页

三种模式使用相同的网页和下载接口。服务器模式必须配置访问密钥；用户打开网页后输入密钥登录，不需要在浏览器存储或手工发送 API 请求头。

```powershell
$env:ORBIT_API_KEY = '替换成你自己生成的长随机密钥'
$env:FREDDEAZY_DATA_DIR = 'D:/FreddeazyServerData'
python run.py --mode server --host 0.0.0.0 --port 8000
```

也可用 `python -m app.launcher --mode server`。服务器默认监听 `HOST`（默认 `0.0.0.0`）和 `PORT`（默认 8000），不自动打开浏览器。请用服务器实际 IP 或域名访问，`0.0.0.0` 是监听地址。

- `/login` 输入 `ORBIT_API_KEY`；登录有效期 12 小时，重启服务或更换密钥后失效。
- 脚本客户端可继续发送 `X-API-Key`。网页文件下载、分段读取使用同一个登录 Cookie。
- 修改源码或推送仓库不会更新正在运行的进程；需要重新部署/重启服务。
- 这是单实例、共享密钥的服务；任务队列在内存中，尚无独立用户账户、配额或多实例任务协调。不要启动多个 Uvicorn worker 共用同一数据目录。
- 下载在服务器执行；部署服务器必须能访问目标平台，电脑上的样本通过不代表服务器网络也能通过。

### Docker Compose

```powershell
Copy-Item .env.example .env
# 编辑 .env，填写自己的 ORBIT_API_KEY
docker compose up -d --build
```

Compose 自动读取 `.env`；直接 Python 启动读取进程环境，不自动加载 `.env`。未填写密钥时 Compose 和服务器入口都会拒绝启动。Docker 只复制 `app/` 和依赖清单，不包含本机 Cookie、视频、其他 worktree 或测试资料。

容器数据存入 `freddeazy_data` 命名卷的 `/data`。密钥和会话 Cookie 均不打包进镜像。命名卷不会自动带入原本机 `cookies/`；需要时手工把自己的平台 Cookie 放入卷内 `/data/cookies/`。升级重建使用同一卷；不要用 `docker compose down -v` 删除需要保留的数据。

默认只向宿主机 `127.0.0.1:8000` 暴露端口，适合通过反向代理访问。需要局域网直连时明确设置 `.env` 中 `FREDDEAZY_BIND=0.0.0.0`。公网使用 HTTPS，并设置 `FREDDEAZY_SECURE_COOKIE=1`。

反向代理需保留原始 `Host`，传递 `X-Forwarded-Proto`；将 `FORWARDED_ALLOW_IPS` 设置为实际可信代理 IP（Compose 中可通过 `.env` 设置）。默认仅信任 `127.0.0.1`；容器中的代理地址通常不同，不要照抄默认值。否则 HTTPS Origin 校验可能失败。应用默认不会自动信任任意代理。

移除了旧 Compose 中没有对应镜像发布流程的 Watchtower；服务器更新由你明确重新构建/部署控制。当前机器没有 Docker，容器配置尚未进行实际镜像构建和容器运行验收。

## 桌面软件

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
```

输出 `dist/Freddeazy-Windows-x64.zip`。完整解压后运行 `Freddeazy.exe`，用户无需另外安装 Python、Node 或 FFmpeg；默认仍在浏览器内操作，下载在用户电脑上执行。

开发时可用 `python -m desktop.launcher`，或者 `python run.py --mode desktop`。桌面源代码入口和打包后的程序共用同一启动器。打包后的下载子进程使用当前 EXE 的 `--worker`；源码运行使用 Python 模块。

静态软件下载页位于 `website/`，可以单独托管。它不承担视频解析和下载；需要在线下载服务时，部署上面的服务器模式。

完整构建和发布说明见 [DISTRIBUTION.md](DISTRIBUTION.md)。

## 数据和功能边界

| 内容 | 本机 | 服务器 | 桌面 |
| --- | --- | --- | --- |
| 平台解析、下载、转码 | 同一份 `app/` | 同一份 `app/` | 同一份 `app/` |
| 默认数据根目录 | 项目目录 | 源码为项目目录；容器为 `/data` | `%LOCALAPPDATA%/Freddeazy` |
| 本机配置 | 自动打开浏览器 | 不打开浏览器、网页登录 | 包内工具、自动打开浏览器 |
| 更新方式 | 停止后重启新源码 | 重新部署 | 重新打包并替换软件包 |

所有模式均可用 `FREDDEAZY_DATA_DIR` 或 `--data-dir` 指定数据根目录，其下使用 `cookies/` 与 `temp_downloads/`。原本机数据位置保持不变。桌面需要原有平台 Cookie 时，手工复制所需文件到桌面数据目录；不要把 Cookie 放进安装包或仓库。

本机和服务器同时运行时应指定不同的数据目录。网页偏好仍保存在各自浏览器，任务列表不会在设备间自动同步。

平台功能修复放在共用核心，只需修改一次；特定模式的启动、配置、打包改动放在对应入口。它们可以独立发布，现有服务器和已发出的桌面包不会随着源码修改自动变化。

## 分支与 worktree

旧 `codex/desktop-download` 和 `feature/public-web-local-merge` 分支及目录暂时保留，作为转型前记录。现在运行三种模式不再需要进入它们，也不需要把主线改动再次复制到旧分支。

后续可临时建立功能分支/worktree 开发，验证后整合回主线。旧 worktree 的清理可另行处理，不影响当前主项目运行。

## 验证

```powershell
python -m unittest discover -s tests -p "test_*.py" -q
node --test tests/test_website.cjs
python scripts/verify_modes.py
```

最后一条会启动本机、服务器、源码桌面及新构建桌面包，检查独立数据目录、网页登录、接口和网页、真实 TikTok/Reddit 视频下载与 Range 读取；桌面包还检查 MP3 和静音，以及在没有系统工具 PATH 的情况下使用包内依赖。报告保存在 `validation_modes/report.json`。无桌面包时可传 `--skip-frozen`；无外网时可传 `--no-media`，但这不代表真实下载通过。
