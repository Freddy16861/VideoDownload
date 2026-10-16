# B站原链接下载故障排查（2026-10-17）

目标：`https://www.bilibili.com/video/BV1kX4y1k7ce?t=6.6`。

## 已确认的原因

- 解析接口能返回标题、封面和 DASH 音视频格式；失败发生在媒体实际传输，不是链接无法解析。
- 在当前网络环境，主节点 `upos-hz-mirrorakam.akamaized.net` 的媒体响应中断，续传出现空响应或 RemoteDisconnected。
- 同一资源官方提供的备用节点 `upos-sz-mirrorcosov.bilivideo.com` 能读取主节点失败位置之后的数据。
- 当前 yt-dlp B站解析逻辑只保留 baseUrl，丢弃 backupUrl，导致重复访问同一个失败节点。
- 单纯切换 HTTP 库或只重试长连接仍然失败；备用节点的长/开放 Range 请求也出现中断及 HTTP 567。

这里描述的是本次样本、时间和网络路径的实际观察，未判定这些节点在所有网络中均故障。

## 修复

- 本项目的 B站适配器保留 API 提供的官方备用地址，不自行构造主机或修改签名查询参数。
- 下载发生连接类错误时，按有限次数切换官方备用地址，保持同一画质、格式和音轨。
- B站媒体使用 512 KiB 有界 Range 请求；文件仍经过实际轨道、时长、大小及任务归属检查。
- 明确关闭本下载器打开的文件和响应，防止失败线路遗留文件句柄、阻挡 Windows 完成改名。
- 对已声明长度但提前结束的响应立即按连接失败处理，避免下载器把零字节响应当作成功的下一片而停滞。
- 私网地址检查、Cookie 范围、外部下载器限制保持有效；安全校验和转码错误不会被当作连接故障进行回退。

## 验证

- 100 项 Python 回归通过，包含备用节点切换、格式保持、失败终止和分段请求精确拼接。
- 原视频 1080P 全段下载及音画合并通过：1920×1080 H.264 + AAC，180.975896 秒，38,383,499 字节。
- 1080P 输出：`validation_modes/bili-direct/temp_downloads/trace.mp4`；请求追踪：`validation_modes/bili-chunk-trace.log`。
- 720P 完整任务接口已通过：1280×720 H.264 + AAC，180.975896 秒，19,651,273 字节，最终轮耗时 67.84 秒；最终结果见 `validation_modes/bilibili-repro/report.json`。
- 最终 Windows EXE 同一视频 720P 完整下载通过：19,651,273 字节，180.975896 秒，H.264 + AAC，66.16 秒；报告 `validation_modes/bilibili-repro/report-desktop.json`。
- 新桌面包已包含 B站回退模块；四种源码/冻结入口的启动、登录和总览检查通过，见 `validation_modes/report-startup.json`。

完整原始日志、下载文件和验证报告保存在本机 validation_modes，已排除出 Git。桌面 ZIP 在 dist；旧桌面软件需要替换新包才能加载修复。本机源码工作进程在新任务中加载更新后的下载代码。

当前桌面 ZIP SHA-256：`df494e894f424bf5e7159d38d3a95ff5bb5027ebcd92b016a3e34999dbe34706`。
