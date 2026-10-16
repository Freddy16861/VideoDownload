# Reddit 匿名下载升级

本次升级继续使用“粘贴链接即可下载”的流程，无需用户提供账号或 Cookie。

## 实现

- 为 Reddit 启用浏览器 TLS 模拟；自动建立访客会话。
- 优先使用 yt-dlp 原有解析。JSON 接口拒绝访客访问时，读取目标帖子的公开播放器信息。
- 用帖子 ID 匹配播放器，不把首页或推荐视频当成目标视频。
- 解析和下载均使用同一套网络封装：校验公开地址、固定连接 IP、逐次检查重定向，跨来源移除显式认证请求头。
- 区分访客失败、网络限制、私密社区和内容不存在，避免把所有错误都说成“需要登录”。

## 本机验收

主项目 62 项自动化测试通过；桌面 worktree 69 项通过；public-web-local-merge worktree 62 项通过。

三个 Reddit 样本均完成实际 HTTP 解析、后台下载、文件获取及 ffprobe 检查：

| 帖子 | 结果 |
| --- | --- |
| `90bu6w` | 13.7 秒，608×1080；原帖是无声动图 |
| `6rrwyj` | 11.84 秒，352×640；含视频和 AAC 音频 |
| `1cl9h0u` | 53.93 秒，720×1042；含视频和 AAC 音频 |

重新打包的 Windows 软件也通过 Reddit 有声视频下载、Range 请求、MP3、静音输出，以及 B站音画合并验收。打包验收使用受限 PATH，验证了软件自带的运行工具。

其他平台当时实际下载回归：YouTube、B站、Instagram、X、微博、抖音、快手、小红书均通过。TikTok 旧样本当时返回状态 10204，升级前封装也有相同错误。后续核对上游发现该样本已标记失效，因此不能据此断言 IP 被封。TikTok 已另行修复并通过三个有效样本的完整下载验收，详见 `TIKTOK_UPGRADE.md`。

详细记录：`validation_reddit_upgrade/report.json`、`validation_reddit_upgrade/results.json`、`validation_reddit_regression/results.json`；桌面完整记录位于对应 worktree 的 `DESKTOP_VALIDATION.json`。

## 同步与范围

Reddit 相关源文件和测试已同步到现有 `codex/desktop-download`、`feature/public-web-local-merge` worktree，保留已有桌面运行目录、打包和官网功能差异；没有 Git 提交或推送。同步哈希见 `validation_reddit_upgrade/worktree-sync.json`。

这是本机样本验收，不代表所有 Reddit 链接都可用。私密、删除、受限内容仍可能失败；VPS 或其他服务器出口需要单独验证。网页播放器结构变化也可能需要维护备用解析。
