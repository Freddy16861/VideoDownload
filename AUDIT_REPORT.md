# OrbitDown 设计执行审计

审计日期：2026-10-12（UTC）。范围：D:\VideoDownload 当前工作区的应用、前端、依赖、启动脚本、容器配置、现有测试，以及本地两份上游源码的文档与许可。

## 结论

未按所述方案完整执行。当前是「自写静态前端 + FastAPI + yt-dlp + 自写抖音/小红书页面解析器」的单体原型。既不是最初的「yt-dlp + Douyin_TikTok_Download_API」双引擎实现，也不是后续的「Cobalt 官方前端 + 透明网关 + Cobalt 后端 + Douyin API」微服务实现。

Cobalt 与 Douyin_TikTok_Download_API 文件夹存在，但应用没有导入或 HTTP 调用它们，启动配置也没有运行它们。不能把源码目录存在视作已经集成。

审计没有修改业务实现；新增 audit_checks.py 作为离线复现工具。没有启动自动更新服务，没有安装依赖，没有实际下载平台视频，没有读取 Cookie 内容，也没有执行公网漏洞探测。

## 设计对照

| 要求 | 实际实现 | 判定 |
| --- | --- | --- |
| 极简统一输入框、解析按钮、标题封面 | app/static 下的自写 HTML/CSS/JS，调用 /api/parse | 基本实现，未做浏览器视觉验收 |
| 剪贴板识别 | 点击粘贴按钮调用 clipboard.readText 并解析；输入事件识别平台 | 部分实现，不是后台自动读取剪贴板 |
| 海外平台使用 yt-dlp（初始方案） | ytdlp_engine.py 调用 yt_dlp.YoutubeDL | 实现解析和下载路径，未实测当前各平台可用率 |
| 国内平台使用 Douyin API | 抖音、小红书使用自写页面抓取；快手仍走 yt-dlp | 未实现 |
| A-Bogus / X-Bogus 签名能力 | 当前 app 内没有接入上游签名器 | 未实现 |
| 直接使用 Cobalt 官方前端（后续方案） | StaticFiles 提供 app/static；没有启动 cobalt/web | 未实现 |
| 全球平台使用 Cobalt 官方后端（后续方案） | 所有非抖音、小红书链接转 yt-dlp | 未实现 |
| 独立微服务与透明分流网关 | Compose 只有 orbitdown 与 watchtower | 未实现 |
| FFmpeg 零磁盘流式合并 | yt-dlp 先写 temp_downloads，再 FileResponse 发送 | 未实现；直链代理单独使用 StreamingResponse |
| 视频画质选择和 MP3 | 海外路径有画质参数和 FFmpegExtractAudio | 部分实现；国内音频和兼容接口存在问题 |
| 国内高清图集 | 解析器中有 gallery，前端支持单图点击下载 | 有实现路径；没有实际无水印/原画验收 |
| 舍弃 MeTube | 当前运行配置没有 MeTube | 符合 |

## 主要发现与代码证据

### 1. P1：两套上游项目没有接入运行链路

- app/extractors/router.py:56 之后只调用 extract_douyin、extract_xhs 或 extract_ytdlp。
- app/extractors/douyin_engine.py:61 从分享页抓取 window._ROUTER_DATA；89 行回退 yt-dlp。
- app/extractors/xhs_engine.py:27 请求页面并解析 window.__INITIAL_STATE__。
- docker-compose.yml:3 只有本地 Python 应用与 Watchtower；Dockerfile:17 只复制 app 与 cookies，没有复制两套上游源码，也没有构建 Node 服务。
- 因此当前无法获得方案中宣称的上游签名算法、身份维护或 Cobalt 下载处理能力。

### 2. P1：零磁盘下载承诺与实际流程不一致，临时文件无人清理

- app/services/download_manager.py:12 设置 temp_downloads，133 行生成本地输出路径，109 行执行 ydl.download。
- app/static/app.js:318 调用 /api/prepare，等待后端完成；app/main.py:115 使用 FileResponse 发送已生成的文件。
- cleanup_file 只有定义与导入，没有调用。600 秒只控制缓存是否复用，不会删除过期文件。失败留下的分片也没有统一清理机制。
- 本次检查 temp_downloads 有 3 个文件，共 78,023,811 字节（约 74.41 MiB）；根目录还存在 .mp4.part 文件。不能据此推断所有文件来源，但足以说明工作区并非无磁盘文件状态。
- app/services/stream_proxy.py 的直链转发确实使用分块 StreamingResponse；这不能代表音画合并也在流式进行。

### 3. P1：公网代理入口缺少目标地址与资源限制

- app/main.py:61 的 /api/stream 接收客户端提供的任意 url，stream_proxy.py:23 直接 requests.get，没有协议、主机、内网 IP 或重定向目标限制。
- 离线模拟确认 http://127.0.0.1:9999/private 会传入请求函数，没有被拒绝。没有实际访问该地址；内网是否可达取决于部署网络。
- /api/prepare、/api/download 没有鉴权、限流、总并发、任务时长、文件大小或磁盘配额控制；相同任务去重不能限制不同链接的资源消耗。
- 这是公开部署前必须处理的入口与资源问题，不能依据 README 的「绑定域名后即可公网使用」直接验收。

### 4. P1：抖音失败路径伪成功，无水印与 1080P 标签缺少校验

- douyin_engine.py:95 在分享页与 yt-dlp 都失败后，直接用 aweme_id 拼接 play/?video_id=...，不验证返回状态或媒体内容，仍返回 status="ok"。
- 作品 ID 被用作 video_id 的替代，没有证明它是有效的视频播放标识。
- 89–93 行只要 yt-dlp 成功就标成「无水印」；152 行替换 playwm；154–157 行固定标为 1080P，没有根据实际宽高或最高码率验收。
- 离线模拟已复现：两个解析路径均失败，结果仍是 ok 和构造的播放 URL。

### 5. P1：Cobalt 接口只有部分 JSON 外形兼容

- app/main.py:45 定义 videoQuality、downloadMode，153 行的处理函数未使用它们，173 行始终选 formats[0].direct_url。
- 离线模拟确认 audio 模式与 360 画质都返回同一个视频地址。
- 对于 DASH，单个视频直链不包含自动合并音轨；没有经过现有 prepare_download 路径，也没有调用 Cobalt 的 tunnel/remux。部分格式的 direct_url 还是原始网页 URL，不能直接当媒体代理。
- 156 行返回 {status:"error", text:...}；本地 cobalt/docs/api.md:172 要求 error 对象与 code。
- 图集 picker 仅在 gallery 存在且 formats 为空时返回。抖音图集只要带背景音乐格式，就会走视频分支，丢失 picker 语义。
- 本地 Cobalt 版本是 api 11.7.1 / web 11.7；不能用返回 tunnel 就认定兼容 10/11 的完整客户端。

### 6. P2：小红书可返回空成功，也没有最高画质选择依据

- xhs_engine.py:83 直接取 h264/h265 数组第一项，没有按分辨率/码率排序。
- 100 行删除特定图片 URL 后缀，不足以证明所有图片均为无水印原图。
- 112 行没有判断 formats/gallery 是否为空。离线模拟空 noteDetailMap 后，返回 ok，formats=0、gallery=0。

### 7. P2：国内音频下载格式与文件名可能不匹配

- douyin_engine.py:164 将 music.play_url 标为 MP3，但没有探测编码或执行 MP3 转码；背景音乐也不等同于整个视频原声。
- app/static/app.js:299–302 的直链分支始终使用 currentResult.default_filename，通常是 .mp4，即使选中的是音频。
- 因此「提取 MP3」在国内直链路径不是经过验证的统一能力。

### 8. P2：智能路由使用字符串包含判断

- router.py:41 用 any(domain in lower_url)，没有解析 hostname。
- 离线模拟 https://example.invalid/?next=douyin.com 被识别成抖音。
- app/static/app.js:76 的前端也用 includes。应基于标准 URL 解析、准确主域/子域匹配，并在短链解析后重新验证目标。

### 9. P2：自动更新会报告假成功，容器更新承诺未闭环

- updater.py:84 执行 pip，但不检查 returncode；之后无条件返回 success=True。
- 离线模拟 pip returncode=1，接口仍报告成功。
- 100 行 old_version 在 current_version 被覆盖之后读取，因此旧版本字段不可靠。
- 仅 reload yt_dlp 与 yt_dlp.version，不能保证已导入的所有 extractor 子模块替换；没有重启与回滚流程。
- /api/system/update 是无鉴权入口，且同步子进程调用在 async 处理函数中会阻塞事件循环；stream_proxy 的同步初始请求也有类似阻塞。
- Compose 的应用是 build:.，没有配置对应的远程发布镜像。Watchtower 本身不构建本地源码，不能仅靠该配置自动部署业务代码更新。

### 10. P2：本地启动可能强制终止其他程序

- run.py 的 free_port 根据 8000 端口找到监听 PID 后执行 taskkill /F，没有核实是否属于此项目。
- 审计未运行该启动脚本，也没有终止用户程序。应在端口被占用时换端口，或只管理自己记录的服务进程。

### 11. 测试不足以支持「全平台、无水印、零磁盘、Cobalt 兼容」验收

- test_all_platforms.py 对抖音、小红书只检查平台识别；主要真实下载用例是 B站、YouTube。test_fb_ins.py 覆盖 Facebook、Instagram。
- 未见国内无水印、快手真实下载、最高画质、音轨存在、Cobalt 参数与错误契约、临时文件清理、代理目标限制的完整断言。
- 现有 Cobalt 测试只断言返回 tunnel/redirect，未下载并验证音画内容。
- 本次没有运行联网视频测试，不能声明这些平台今天实际可下载；现有测试源码也不能证明历史测试曾通过。

## 原方案自身需要纠正

1. 本地 Douyin_TikTok_Download_API/README.zh-CN.md 的 v5 平台表列出抖音、TikTok，没有小红书与快手。不能直接假设这一项目能实现三大国内平台覆盖；需要平台适配器或其他经验证的引擎。
2. 本地 cobalt/web/package.json:13 与 cobalt/web/LICENSE 标明 CC-BY-NC-SA-4.0，带非商业限制。Cobalt API package.json:20 标为 AGPL-3.0。微服务分离不自动消除各组件自身的许可要求。
3. CC 官方条款说明非商业与相同方式共享要求。因此，直接使用这份官方前端并计划广告/会员变现，不能沿用「随便商用、100% 私有、没有法务风险」的结论。修改后的 AGPL 程序通过网络提供服务时有对应源码提供要求；不能简单推导独立网关也必然适用同一许可证，应按实际集成与分发方式核查。
4. 当前自写前端没有被证实复制官方前端，本次不据此判定侵权；许可问题主要影响未来「直接用 Cobalt」这条路线。
5. 许可证并不构成所有内容下载与再利用权限的全面保证；「100% 官方无水印原画」「接口变动免疫」「永不失效」都不是当前实现可以验证的工程承诺。

许可来源：本地两套源码 LICENSE/package.json；官方说明 https://creativecommons.org/licenses/by-nc-sa/4.0/；AGPL 正文 https://www.gnu.org/licenses/agpl-3.0.html（本次网页抓取超时，使用本地完整许可证核对第 13 条）。agent-reach/Jina 读取没有返回正文，CC 官方页面通过网页工具读取成功。

## 本次离线复现结果

运行 python audit_checks.py，正常退出。8 组探针均得到下列观察；这些是缺陷复现，不是产品通过验收。

| 探针 | 结果 |
| --- | --- |
| URL 查询参数里包含 douyin.com | 误判为 douyin |
| 快手路由 | yt-dlp |
| 抖音分享页与 yt-dlp 都失败 | 返回 ok 与未验证地址 |
| 小红书空媒体数据 | 返回 ok，0 格式、0 图片 |
| Cobalt audio / 360 参数 | 相同视频直链 |
| Cobalt 错误响应 | text 字段，无 error.code |
| 代理传入 localhost 地址 | 请求函数收到该地址 |
| pip 失败退出 | success=True |

## 建议整改与验收顺序

1. 先选择最终架构并更新设计：保留自写 UI + Python/yt-dlp，或明确引入 Cobalt 后端；官方前端的商业使用需先解决许可。为小红书、快手单独确认引擎覆盖。锁定上游版本，不按宣传示例盲目用 latest。
2. 修复代理目标验证、重定向/DNS 地址检查、鉴权、限流、任务并发与资源配额，以及抖音/小红书空成功。
3. 真正接入国内 API 与可验证的平台适配器；用真实作品 ID、媒体探测和明确的失败结果替代构造播放地址。
4. 决定是否严格执行零磁盘：需要流式音画合并/音频转码、客户端取消与进程回收；若允许临时落盘，应明确容量、过期清理、失败分片清理，并修正文档。
5. 若保留 Cobalt 兼容接口，补齐 audio/mute/quality、DASH 音轨合并、picker、错误代码，并用实际目标版本官方客户端验收。
6. 使用可公开访问且获授权的真实测试链接覆盖 YouTube、X、Instagram、B站、抖音、小红书、快手的视频/音频/图集；验证实际编码、宽高、音轨、内容是否含水印、失败反馈及文件生命周期。

当前可归类为「部分下载功能原型」，不能归类为「设计方案已完成」或「可直接公开上线的万能无水印下载站」。
