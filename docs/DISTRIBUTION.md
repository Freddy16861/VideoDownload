# 静态官网 + Windows 本地完整版

当前实现按本地开发交付，没有发布网站或上传二进制。

## 与统一主线的关系

本机、服务器、桌面均从当前项目构建，无须切换到旧桌面分支。
桌面启动器只负责冻结包的工作进程分发，其余启动与路径策略共用 `app.launcher` 和 `app.runtime`。
服务器网页是另一个运行入口，见 [RUN_MODES.md](RUN_MODES.md)；本文件的“官网”专指 `website/` 静态软件下载页。

## 产品边界

官网是静态介绍和软件下载页，不提供远程解析或视频中转，不需要 VPS。
完整版复用现有本地 FastAPI 界面，通过 Windows 便携启动器运行。
视频请求、音画合并、MP3 和静音处理均在用户机器执行。
现有公开样本验收不是全平台成功率承诺，Cookie 不随包分发。

## 构建 Windows x64

在 Windows x64、Python 3.12 下运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
```

脚本在项目内建立隔离环境并安装锁定依赖；从构建机 PATH 复制 ffmpeg.exe、ffprobe.exe、node.exe。
产物：`dist/Freddeazy/`、`dist/Freddeazy-Windows-x64.zip` 和 SHA-256 文件。
可以传入 `-SkipInstall` 复用已准备环境，传入 `-Python` 指定 Python 3.12。可用 `-BuildPython` 指定已有构建环境的 Python（适合复用已安装依赖；不会复制或修改旧 worktree 源码）。
包中包含组件版本、构建配置、依赖 metadata/licenses 和现有归属说明。

启动：完整解压 ZIP，双击 Freddeazy.exe。控制台关闭即退出。
`Freddeazy.exe --diagnostics` 显示打包路径和工具位置。
`Freddeazy.exe --no-browser --port 8765` 用于冒烟测试。
冻结包子进程使用 `Freddeazy.exe --worker`，不会调用 exe 执行 `-m pip`。

## 本地数据

本机和服务器源码运行默认沿用项目 cookies 和 temp_downloads；源码桌面入口与冻结桌面包默认使用用户数据目录。
冻结包写入 `%LOCALAPPDATA%/Freddeazy`，不向安装目录写临时视频。
可通过 `FREDDEAZY_DATA_DIR` 指定目录。Cookie 永不从浏览器自动提取。

## 发布官网

上传 `website/` 到 Cloudflare Pages，或进入该目录执行 `npx wrangler deploy`。
官网不依赖后台、数据库、构建过程或第三方前端 CDN。
Workers Static Assets 的部署配置在 website/wrangler.jsonc；Pages 可直接上传静态文件。
第一次发布时不必绑定自有域名。

发布软件包至自己的静态发布渠道后，用脚本填写真实 HTTPS 地址：

```powershell
python scripts/configure_release.py --url https://your-release-host/Freddeazy-Windows-x64.zip --artifact dist/Freddeazy-Windows-x64.zip --version 0.1.0
```

脚本读取实际文件生成大小与 SHA-256，写入 website/release.json。
下载页面会校验配置；未配置、加载失败或地址无效时不提供假下载链接。
官网的复制链接入口只在读取到有效发布信息后启用。

## 桌面分支历史验证（统一前，2026-10-16）

- 60 项 Python 回归测试通过；4 项官网发布状态测试通过。
- 真正的 PyInstaller Windows x64 包已启动，健康接口和本地 UI 正常。
- 将 PATH 限制到 Windows System32 后，FFmpeg/ffprobe/Node 均从包内找到。
- 含中文和空格的数据目录通过验证；修复了 ffprobe 输出被按 GBK 解码的问题。
- X 公开视频：完整音视频 539,283 字节，Range 分段读取通过。
- 同一样本：MP3 77,907 字节（仅 MP3 音轨）；静音 485,969 字节（仅视频轨）。
- B站公开样本 BV117411r7R1：360p 输出 43,223,618 字节，含视频与音频。
- 官网检查了桌面 1280×900 和手机 390×844 视口，无横向溢出；导航、FAQ、未发布下载状态正常，无浏览器错误日志。
- 原始软件验收结果见 DESKTOP_VALIDATION.json；复跑命令：`python scripts/smoke_desktop.py --merge-sample`。

这是本机上的依赖路径隔离验证，未在干净 Windows 虚拟机上验证，也未重新验收全部平台。

## 公开发布前

1. 在无 Python/Node/FFmpeg 的干净 Windows x64 机器测试解压、启动、下载、合并与退出。
2. 按目标平台验证网络访问和 Cookie 可选流程；不把历史本机结果当成新包全平台验收。
3. 检查 `dist/Freddeazy/COMPONENTS.txt`；FFmpeg 构建可能启用 GPL，需提供适用许可证以及该二进制的完整对应源代码（含依赖及构建脚本）。不能仅用上游主页代替这项义务。
4. 当前构建是未签名预发布包。对外发布前决定签名方式、版本维护及软件包的分发许可证。
5. 检查 SHA-256，上传后再更新官网发布信息。没有自动上传、推送或公开发布步骤。
