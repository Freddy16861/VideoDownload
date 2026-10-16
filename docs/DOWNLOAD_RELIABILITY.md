# 下载可靠性开发与验证

开发分支：`codex/download-reliability`；与原 main 工作目录分开。各阶段独立本地提交，合并与推送须另行确认。

## 行为

- 失败保留兼容的 `error` 字符串，并增加 `error_info`：code、phase、message、action、retryable。原始上游错误不直接返回页面；仅本地 worker 日志可能含敏感地址，不应直接共享。
- worker 通过 stdout JSON 返回安全错误。解析、下载、处理和校验的错误类型统一；403 只表示访问被拒绝，不据此推断 IP 被封或 Cookie 失效。
- 一个任务最多 3 轮解析、6 次媒体尝试，包含 B站官方备用源。传输层及分片内部重试关闭，失败分片不能跳过；外层 worker 期限为 600 秒。平台解析器自身固定的回退仍保留，受任务总期限约束。
- 网络错误、限流和明确过期的媒体地址可自动恢复。等待时间递增；429 至少等待 5 秒并尊重 Retry-After；需要等待超过 60 秒时停止自动重试。取消会终止该任务的工作进程与子进程。
- 每轮重新解析相同的原作品地址；成功取得过资源后，后续必须保持作品标识及所选视频/音轨格式、画质、编码、语言。发生变化即停止，避免错下或隐性换画质。
- B站可切换原接口提供的官方备用源。线路切换及整轮重试从头下载，清除本任务旧媒体；不承诺跨线路或跨重启断点续传。
- B站每个 Range 响应核对区间、总长度及可用的 ETag/Last-Modified。源对象变化或响应错位不能拼入文件。
- 最终文件核对轨道、画质、大小及已知时长；源格式明确含音频时，正常视频必须保留音轨。源音轨信息未知时不能保证识别其是否本应有声。
- 自动恢复后的文件执行整段严格解码；`FREDDEAZY_STRICT_MEDIA=1` 可对所有任务启用。它增加耗时，仍受总期限约束。直接流式转发无法在发送全部内容前保证整段解码，具备长度时检查传输长度；转码输出在发送前检查轨道。
- 文件就绪不等于浏览器已保存。保存前检查文件是否仍可访问；缓存过期与任务丢失均提供重新下载入口。网络断开后的“继续查询”沿用原任务编号。
- 复制诊断只包含任务编号、平台、模式、画质、错误类别、失败阶段、代码版本及引擎版本，不包含原始链接、Cookie、密钥或日志。源码进程启动时记录代码版本；修改后需要重启。

## 验证入口

```powershell
python scripts/verify_reliability.py
python scripts/verify_reliability.py --live --platform bilibili --modes video,audio,mute
python scripts/verify_reliability.py --live --runtime server
python scripts/verify_reliability.py --live --runtime desktop --executable dist/Freddeazy/Freddeazy.exe --platform bilibili
```

第一条运行离线 Python/JavaScript 回归，真实样本明确标记为 skipped。真实验收清单位于 `tests/media_samples.json`，默认每个平台测试 video，可用 `--modes` 扩展。无声音源不要求音轨，其 MP3 模式明确跳过；快手清单使用历史视频验收链接，图集需另行验收。每个测试服务使用独立数据目录、临时端口，不自动复制本机 Cookie。

报告保存于 `validation_modes/reliability/report.json`，包含代码版本、是否存在未提交改动、运行模式、实际服务版本，以及使用 EXE 时的哈希。每个真实样本核对任务、完整 HTTP 文件、Range、字节数、轨道、时长与整段解码。

状态含义：passed 已通过；failed 校验或程序异常；blocked 网络、访问权限、限流、超时或样本不可用等条件阻止完成；skipped 未执行。blocked 不表示已证明与程序无关，应结合本地日志复查。返回码 0 为无失败/阻碍，1 为失败，2 为存在阻碍；skipped 不代表真实下载通过。

浏览器回归：安装或复用 Playwright Core 后运行 `node tests/reliability_browser.cjs`。可通过 NODE_PATH 指定其位置，CHROME_PATH 指定 Chrome。浏览器回归使用模拟任务响应及真实本地文件接口，验证状态、诊断、重新下载、继续查询、取消、过期任务与移动布局，不替代真实平台下载。

桌面构建：运行 `scripts/build_windows.ps1`，版本信息被写入包内。必须在代码提交后构建并确认 dirty=false；开发产物位于本 worktree 的 dist，不覆盖稳定版。

## 边界

任务记录仍在内存中，页面队列不跨刷新保留，尚无跨重启续传。未增加多实例协调或账户配额。Docker 与公网部署不在本轮验收范围。
