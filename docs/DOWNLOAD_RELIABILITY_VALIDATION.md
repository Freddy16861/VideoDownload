# 下载可靠性验收（2026-10-17）

四阶段开发在独立 worktree `C:/Users/YOUR_USER/.codex/worktrees/download-reliability/VideoDownload` 的 `codex/download-reliability` 分支完成。原 `D:/VideoDownload` 的 main 保持 `6b6c5ac`，没有合并、推送或发布。

## 实现与版本

- 错误协议：`dc7640b`。安全错误类别、阶段、下一步操作及自动重试属性，保留任务接口原有字符串字段。
- 恢复策略：`d42c3d2`、`7501af6`。统一尝试次数和总期限，可中断退避，限流等待，官方备用源，重新解析时保持作品及格式。
- 完整性：`0fa013c`，补充检查 `1b5a819`。预期音轨、分段范围和资源标识、恢复后的整段解码；缺少 Content-Length 时按 Content-Range 核对字节数，间歇缺少 ETag 时保留已知标识。
- 页面及验收：`b0892d1`。恢复状态、处理建议、安全诊断复制、文件过期后重新生成、继续查询原任务、统一真实样本清单及报告。
- 构建及样本补充：`cb677df`、`112ec5d`、`e0096ea`。许可证换行不再使干净构建误报 dirty，修正无声音源和快手视频样本配置。

最终运行代码提交：`1b5a819019537881344b53fdf107ec216d4f1089`。本验收文件之后的文档提交不改变运行代码。安装包内 build-info 明确记录上述提交，dirty=false。

## 自动与浏览器验证

| 检查 | 结果 |
| --- | --- |
| Python 回归 | 124 通过 |
| JavaScript 回归 | 7 通过 |
| 浏览器交互 | 9 通过 |
| 本机、服务器、源码桌面、冻结 EXE 启动 | 4 个入口通过 |

浏览器验证包含恢复状态、诊断复制、文件过期再下载、真实本地文件保存、断线后查询原任务、恢复期间取消、任务过期、移动端无横向溢出和无脚本异常。桌面入口额外检查仅系统 PATH 环境下使用包内 FFmpeg、ffprobe、Node，以及登录和项目总览。

## 实际平台样本

| 平台 | 入口 | 结果 |
| --- | --- | --- |
| youtube | 源码本机 | 通过 |
| tiktok | 源码本机 | 通过 |
| reddit | 源码本机 | 通过 |
| douyin | 源码本机 | 通过 |
| kuaishou | 源码本机 | 通过 |
| xiaohongshu | 源码本机 | 访问受限，未完成 |
| instagram | 源码本机 | 通过 |
| twitter | 源码本机 | 通过 |
| bilibili | 最终 Windows EXE | 视频、MP3、静音均通过 |

共 8 个不同平台的公开视频样本通过，小红书 1 条样本因 access_denied 未完成。测试使用独立数据目录，没有自动复制稳定版 Cookie；这不证明所有小红书链接都不可用，也不代表所有其他平台链接都已覆盖。

最终桌面包原 B站故障视频：

| 输出 | 字节数 | 时长（秒） | 轨道 | 总验收耗时（秒） |
| --- | --- | --- | --- | --- |
| video | 19,651,273 | 180.975896 | video, audio | 151.48 |
| audio | 4,344,889 | 180.976327 | audio | 25.22 |
| mute | 15,711,496 | 180.900000 | video | 69.75 |

每条通过的真实测试均检查完整 HTTP 文件、Range 读取、字节数、轨道、已知时长、画质上限及整段解码。B站视频记录实际出现 switching_source，证明本轮环境中走过备用源恢复。源码本机的原 B站故障视频此前也已通过完整下载及解码。

服务器模式另以 TikTok 完成 video/audio/mute 三项真实下载与完整性检查。该轮运行代码为 e0096ea；之后只增加了 B站分段响应保护及其网络错误识别，TikTok 实现未变。最终本机其他八平台及 EXE 均记录 1b5a819、dirty=false。

早期清单误将原本无声的 Reddit 样本要求为含音轨，并误用快手图集链接。已核对源音轨信息、历史视频验收链接，修正后两项重跑通过；旧报告保留用于追溯，没有降低正常有声视频的音轨要求。

## 开发包与证据

- 开发包：`dist/Freddeazy-Windows-x64.zip`，仅位于本 worktree，没有覆盖原目录安装包。
- ZIP SHA-256：`78fc64a06561c4f90399d51ee521e632d11ec5fa7f9fb0f827315614f3b53db5`。
- EXE SHA-256：`5fccdc9a2fb9a7fd1de0ac5295ec1c76ce08c0871594307b470d4baffa91622a`。
- 汇总：`validation_modes/reliability-final/report.json`。
- 离线日志：`validation_modes/reliability-offline/`。
- 最新源码多平台报告：`validation_modes/reliability-source-final/report.json`。
- 最终 EXE 三种 B站输出：`validation_modes/reliability-desktop-final/report.json`。
- 服务器三种输出：`validation_modes/reliability-server/report.json`。
- 浏览器报告及桌面/手机截图：`validation_modes/reliability-browser/`。
- 四入口与安装包哈希对应关系：`validation_modes/report-startup.json`。

媒体、日志、Cookie、构建缓存及安装包均不提交 Git。详细行为、验收命令和错误协议见 [下载可靠性说明](DOWNLOAD_RELIABILITY.md)。

## 验证边界

小红书公开样本受限，尚未取得其真实下载通过记录。没有验证 Docker、公网部署或干净 Windows 虚拟机。尚无跨重启断点续传、持久任务历史或多实例队列；跨线路重试从头下载。完成严格解码会增加处理耗时，仍受任务总期限限制。
