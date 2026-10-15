# Freddeazy

本机视频下载工具，采用 FastAPI、yt-dlp 和国内平台专用解析器。前端为项目自写页面，没有接入 Cobalt 官方前后端或 Douyin_TikTok_Download_API 微服务。

## 当前状态

2026-10-12：53 项后端回归测试通过。YouTube、B站、Instagram、X 的此前公开样本通过完整 HTTP 下载；本轮抖音、快手的视频、MP3、静音与网页实际下载入口均通过。快手公开图集的 4 张图片也通过完整下载及图像检查。样本通过不代表所有链接或长期稳定性已验证。

抖音已接入公开移动端详情接口及主备回退，快手已接入移动分享页、桌面页回退与精确作品匹配。小红书已修正浏览器请求配置，1 个无 Cookie 公开视频通过解析与完整 HTTP 下载（1280×720、91.4 秒，含音轨）；图集、LivePhoto 和其他链接尚未验收。其他网站由 yt-dlp 尽力解析，未逐个平台验收。

验收证据见 [BACKEND_DELIVERY.md](BACKEND_DELIVERY.md)、[ACCEPTANCE_XHS.json](ACCEPTANCE_XHS.json)、[ACCEPTANCE_DOMESTIC_VIDEO.json](ACCEPTANCE_DOMESTIC_VIDEO.json)、[ACCEPTANCE_DOMESTIC.json](ACCEPTANCE_DOMESTIC.json) 及此前四平台的 [ACCEPTANCE_HTTP.json](ACCEPTANCE_HTTP.json)。旧诊断记录不代表最新状态。

## 前端操作

页面提供视频、MP3 音频、静音视频三种模式，画质上限与实际可用画质分开显示。多个分享链接可分行粘贴，任务按顺序处理；支持真实下载进度、取消、重试、完成后自动保存或手动保存。可自定义文件名，设置平台/日期前缀，切换浅色/深色/系统主题，记住画质及保存偏好。偏好存于浏览器，任务列表仅保留在当前页面。

功能参考本地 Cobalt 的设置及队列设计，页面为独立实现；字幕、多音轨语言选择及浏览器本地转码尚未实现。前端验收见 ACCEPTANCE_FRONTEND.json；小红书 MP3/静音输出的实际轨道检查见 ACCEPTANCE_XHS_FRONTEND_MODES.json。

## 本机启动

需要 Python 3.12、PATH 中的 FFmpeg / ffprobe 和 Node.js 20 或以上。当前环境已验证这些依赖。

```powershell
python -m pip install -r requirements.txt
python run.py
```

默认地址 http://127.0.0.1:8000；被占用时启动器寻找空闲端口，以启动输出为准。旧进程需要关闭后重启才能加载新代码，不按端口强制结束其他进程。

默认仅允许本机访问。ORBIT_API_KEY 可启用 API 密钥检查，客户端通过 X-API-Key 发送；现有网页没有远程密钥输入流程。公网和 Docker 尚未验收，请使用本机启动作为本轮基线。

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
python -m unittest discover -s tests -p test_backend.py -q
python tests/acceptance_http.py
python tests/acceptance_domestic_video.py
python tests/domestic_acceptance_http.py
```

第二条启动独立测试服务并实际下载公开样本，结果保存为 ACCEPTANCE_HTTP.json，视频放在 validation_http/。需要可访问目标平台的网络。

/api/jobs 支持创建、查询及取消任务。Cobalt 风格接口仅是部分适配，未完成官方客户端兼容验收。运行期间不自动升级依赖，停服升级后应重新验证。旧 audit_checks.py 等探针针对旧接口，不能代替当前测试。
