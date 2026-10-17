# 六项审计缺陷修复验收（2026-10-17）

开发目录：`C:/Users/YOUR_USER/.codex/worktrees/download-reliability/VideoDownload`。
分支：`codex/download-reliability`。原 `D:/VideoDownload` 的 main 保持 `6b6c5ac`。

开始时已核实并推送修复前快照 `3544ac7`；远端已存在该提交。本轮修复逐项本地提交，没有合并 main、发布软件或推送新修复。

## 修复结果

| 项目 | 实现 | 专项验证 |
| --- | --- | --- |
| 共享任务取消隔离 | 对共享工作任务登记消费者；取消一个任务只移除该消费者，最后一个取消者才停止工作进程，等待旧进程收尾后再接纳重试 | 两个窗口共用一个下载，取消 A 后 B 成功；全部取消只停止一次 |
| 小红书全部画质 | 保留全部可用视频流、去除重复地址、保留分辨率与码率，经过国内平台下载适配器按画质上限选择 | 同源 1080P/720P 均保留，720P 可选，360P 不可用时明确失败 |
| 遗留转码目录回收 | 启动与定时清理仅回收本数据目录中 orbit-transcode-* 的闲置目录；跳过活动租约、未知目录、符号链接和 junction，删除前核对路径及文件代次 | 过期目录回收；活动、刚创建及链接目录保留 |
| 按媒体大小调度资源 | 选定流后申请预算，父进程准入后再传输；已知大小按输入及合并/输出开销估算，未知大小按上限保守预留，响应长度可修正；不足时等待并可取消 | 两个真实工作进程在 1 MiB 测试预算下同时获得小媒体租约；等待、取消、租约释放及文件占用恢复通过 |
| 旧流式入口错误统一 | 返回稳定错误类别、阶段与处理建议，移除上游原始异常及 FFmpeg 错误文本回传 | 签名地址和 Cookie 测试标记不出现在响应中；忙碌、拒绝访问和一般失败结构一致 |
| 兼容接口画质上限 | 选取上限内最高画质；无合适资源返回错误，不再回退到更高画质；未知分辨率仅 max 可选 | 请求360P而源只有1080P时失败；无序格式、未知分辨率及按尺寸识别通过 |

资源等待包含原有600秒任务总期限。扩容等待期间只保留已占用空间，释放尚未使用的预算，避免两个任务相互等待；Windows 快照文件短暂占用使用有界重试。源尺寸信息未知时仍按保守上限调度，不承诺任何两个大型任务都能同时运行。

## 提交

```text
8742770 Release unused allowances while transfers wait for storage growth
f79e3e0 Retry transient Windows locks on storage admission snapshots
068e67d Verify resource waiting in the browser and close storage accounting races
6ac9571 Enforce requested quality ceilings in compatibility responses
8e238c1 Return safe structured failures from legacy streaming downloads
3cc37d4 Admit downloads by media storage needs and wait for shared capacity
db33803 Reclaim orphaned transcode directories without touching active or linked data
1e73b84 Preserve all available Xiaohongshu video quality levels
66d9c50 Detach cancelled job consumers without stopping shared downloads
```

交付包运行代码：`8742770f0efd4dc4258fb2114cd3e83e46dccb5c`，dirty=false。之后的验收文档提交不改变运行代码。

## 验证结果与版本对应

- 144 项 Python 回归通过，8 项 JavaScript 回归通过。
- 10 项浏览器交互检查通过：资源等待、备用源状态、诊断复制、文件过期、浏览器保存、断线后原任务续查、取消、任务过期、移动布局及脚本异常检查。
- 本机、服务器、源码桌面、冻结 EXE 四种启动入口通过，包括服务器登录、总览及仅系统 PATH 环境下找到包内工具。
- 源码8个平台的公开视频通过：B站、YouTube、TikTok、Reddit、抖音、快手、Instagram、X。运行代码为068e67d。
- 小红书另以此前成功的完整分享链接，无Cookie复制，video/audio/mute三项通过。每条额外按原样本91.417143秒验证时长及完整解码。旧短链接未作为成功样本使用。运行代码为068e67d。
- 冻结包 f79e3e0 的 B站、TikTok video/audio/mute 六项完整验收通过；包含完整HTTP文件、Range、字节数、轨道、时长和整段解码。
- 最终交付包8742770补上扩容互锁保护后，再次通过四入口启动，以及 TikTok 三模式和 B站 MP3 四条真实媒体检查。该项新保护另有专项模拟及两个真实工作进程回归；没有将早期包的结果冒充为最终包结果。

## 交付物与证据

- 开发包：`dist/Freddeazy-Windows-x64.zip`。
- ZIP SHA-256：`0d0e898b81d59795c4ba0beae39ee1060b5fdede053fd59e4bf520d12f6615fb`。
- EXE SHA-256：`d202a8a4a56047af6967cc0ac4e0e2e001654ad181c0d52380f67e76bf0c319c`。
- 汇总：`validation_modes/audit-six-summary/report.json`。
- 离线测试日志：`validation_modes/audit-six-offline/`。
- 源码8平台：`validation_modes/audit-six-source/report.json`。
- 小红书三模式：`validation_modes/audit-six-xhs/report.json`。
- 冻结完整矩阵：`validation_modes/audit-six-desktop-final/report.json`。
- 最终交付包：`validation_modes/audit-six-shipping-tiktok/report.json`、`validation_modes/audit-six-shipping-bili/report.json`。
- 四入口及最终ZIP对应关系：`validation_modes/report-startup.json`。
- 浏览器报告和截图：`validation_modes/reliability-browser/`。

源码、测试及本说明进入 Git；Cookie、视频、日志、构建缓存和ZIP不提交。旧开发包保留于本 worktree 的 `dist/audit-six-baseline/` 和 `dist/audit-six-pre-growth/`，原 main 目录的安装包未覆盖。

## 范围

本轮仅处理六项缺陷及直接相关的资源竞争保护。任务持久化、跨重启续传、国内平台时长/音轨元数据完善、Host允许列表、CI与代码签名等审计项仍待后续处理。没有进行Docker、公网部署或干净Windows虚拟机验收。样本通过不代表全部链接长期可用。
