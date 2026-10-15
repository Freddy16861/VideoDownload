# GitHub 国内下载方案筛选

检索及源码核对日期：2026-10-12。此次为候选方案研究与独立网络验证，没有把候选代码直接接入运行中的应用。

## 优先候选

1. ucmao/media-parser — https://github.com/ucmao/media-parser
   Python / Flask，三个国内平台均有独立源码解析器；MIT。可按纯 API 模式运行，适合现有 FastAPI 前置分流。源码有移动端抖音 Feed 主备接口、快手移动/桌面路由回退、小红书桌面/移动页面解析。应优先验证与采用具体有效链路，而不是无审查替换整个后端。源码中的部分 HTTP 请求关闭了证书校验，不能原样照搬到当前安全请求层。

2. JoeanAmier/XHS-Downloader — https://github.com/JoeanAmier/XHS-Downloader
   Python，小红书专用，支持视频、图集、LivePhoto、API 和续传；GPL-3.0。提供 /xhs/detail；文档要求完整作品分享参数，Cookie 可选，但异常或较高画质可能需要有效访客 Cookie。未直接运行上游完整程序；后续按其请求配置修复现有解析器并完成一个公开视频下载，见下文。复用前须按其许可处理，不能宣称代码全部归自己。

3. Evil0ctal/Douyin_TikTok_Download_API — https://github.com/Evil0ctal/Douyin_TikTok_Download_API
   Apache-2.0，现有本地仓库，适合需要抖音/TikTok 完整身份管理与签名服务的场景。独立签名测试证明算法可调用，但此前本机匿名浏览器未获得 UIFID，Web detail 实测403。普通抖音视频可优先验证更轻的移动接口，完整身份服务作为其他能力的候选。

4. tamnd/xiaohongshu-cli — https://github.com/tamnd/xiaohongshu-cli
   Go，Apache-2.0，有匿名 a1 / webId 会话与页面优先、签名 API 回退实现。源码明确 web_session 不在此匿名引导中获取；它不是现成的视频下载后端。适合作为匿名访问及 token 管理的研究参考，未本机验收。

## 未选为主方案

- jiji262/douyin-downloader：README 当前明确 CLI 单作品下载受请求校验阻断，刷新 Cookie 和重试不能解决。不能因高星直接视为可用替代。
- Janusilver/multiplatform-downloader：能研究平台处理方式，但 LICENSE 为保留所有权利，仅个人学习/归档，禁止商业用途。不是当前网站直接复制复用的优先候选。
- icekale/rednote-downloader：已有网页及抖音/小红书整合，但依赖其他解析组件，公开说明仍承认风控失败及水印候选，未本机验收。

## 本机独立实测

依据 media-parser 公开移动 Feed 方案访问两个已用抖音样本。两个主备节点的四次请求均返回 HTTP200、status_code0，并精确包含目标作品 ID，结果见 GITHUB_CANDIDATE_PROBES.json。只匹配目标 ID，不能把推荐列表第一项当目标。

进一步完整下载的结果保存为 GITHUB_CANDIDATE_DOWNLOADS.json。第一个样本7604129988555574538实际下载98,843,516字节，ffprobe时长816.878005秒，HEVC1048×720与AAC音轨。这是方案有效的实测证据，不是已完成与现有网站的集成验收，也不是全平台稳定性或无水印视觉验收。

此前快手公开图集4张图片的实际下载记录在ACCEPTANCE_DOMESTIC.json。

## 小红书后续验证

2026-10-12：核查 XHS-Downloader master（源码标识 2.8 stable）的请求和解析实现。它读取作品页面的 INITIAL_STATE，并非独立的免风控解析服务。Cookie 可选；高画质建议使用访客 Cookie；文档说明浏览器 Cookie 自动读取功能已失效。

按上游 Chrome146 与页面请求头配置测试 5 个已有公开样本（保持 TLS 校验，不使用用户 Cookie）：3 个短链仍返回 300031，1 个长链进入登录页，1 个长链取得精确目标作品。原有解析器请求同一成功样本时进入登录页。发现 safe_get 将传入的 impersonate 参数忽略并固定为 Chrome120；修复为允许解析器指定版本，小红书采用 Chrome146 并使用匹配的页面请求头。其他调用默认仍使用 Chrome120。

现有应用的 /api/parse → /api/stream 完整下载成功：18,408,426 字节，91.417143 秒，H264 1280×720 与 AAC 音轨；/api/json 返回视频 tunnel，未再误把视频封面当图集。证据见 ACCEPTANCE_XHS.json，样本文件 validation_http/xhs-video-verified.mp4。图集、LivePhoto、无水印视觉效果与长期稳定性未验收。未安装或整套接入 XHS-Downloader，以上是现有解析器的独立修复和样本验收。

用户随后提供了关闭下载的视频 6abcc7300000000018029cc9（关闭下载状态来自用户说明，页面未返回可独立确认的开关字段）。现有应用无登录、无 Cookie，通过 /api/parse → /api/stream 完整保存 32,739,947 字节；FFprobe 确认 H264 1280×720、AAC 音轨、282.006349 秒，FFmpeg 全片解码通过。证据见 ACCEPTANCE_XHS_DOWNLOAD_DISABLED.json。媒体元数据记载源视频为 1920×1080，但本次匿名页面仅提供 1280×720 的可下载流；未宣称获得 1080P。照片不再作为后续重点。
