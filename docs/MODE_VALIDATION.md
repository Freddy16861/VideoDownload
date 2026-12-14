# 统一运行模式验收（2026-10-16）

代码已整理在 `D:/VideoDownload` 的 main 工作区；没有创建合并提交、推送或删除旧分支/worktree。今后本机、服务器和桌面都使用本目录的共用应用。启动和数据配置见 [RUN_MODES.md](RUN_MODES.md)。

## B站原链接修复追加验收（2026-10-17）

- 原链接 `BV1kX4y1k7ce` 主线路中断、缺少官方备用回退及 Windows 残留文件句柄问题已修复；增加 512 KiB 分段和短响应检测。
- 100 项 Python 回归通过；原视频1080P完整下载及最终源码/桌面EXE的720P完整下载通过，均约181秒且音视频齐全。
- 当前 ZIP SHA-256：`df494e894f424bf5e7159d38d3a95ff5bb5027ebcd92b016a3e34999dbe34706`。
- 最终证据 `validation_modes/bilibili-repro/final.json`；详见 [B站修复记录](reports/BILIBILI_DOWNLOAD_FIX.md)。
- 下方保留转型与总览加入时的历史验证记录，旧 ZIP 哈希不代表当前交付物。

## 项目总览追加验收（历史）

- 新增 `/overview`，启动默认进入总览；下载页面可返回总览。
- 本机入口、服务器真实地址保存/刷新保留/清除、桌面包入口在浏览器验证通过；服务器未配置时不会伪装成已上线。
- 92 项 Python 回归通过（含 4 项总览相关测试）。
- 总览加入后的本机、服务器、源码桌面、冻结桌面四个入口启动/登录/总览检查全部通过，报告为 `validation_modes/report-startup.json`。本轮未重复媒体下载；下方完整下载记录对应总览加入前的同一下载核心。
- 当前桌面 ZIP SHA-256：`32875eff8445a9f46da63cb71732df3b2c0479c18c6e07990df99aadb91df1aa`。
- 页面截图：`validation_modes/project-overview.png`。

## 转型时的完整下载验收

- 88 项 Python 回归通过，包括原后端、TikTok/Reddit、桌面路径、服务器登录和新增 Windows 文件占用回归。
- 4 项静态软件下载页状态测试通过。
- Python 源码语法、前端脚本语法及 Git 差异空白检查通过。

## 实际运行

| 入口 | 结果 | 检查 |
| --- | --- | --- |
| local | 通过 | runtime_and_data, ui_and_health, tiktok, reddit |
| server | 通过 | runtime_and_data, browser_session_login, ui_and_health, tiktok, reddit |
| desktop | 通过 | runtime_and_data, ui_and_health |
| desktop-frozen | 通过 | runtime_and_data, ui_and_health, tiktok, reddit, tiktok-audio, tiktok-muted |

每种有媒体检查的入口都完整下载 TikTok 和 Reddit 公开视频，保存文件、验证真实音视频轨道和 HTTP Range 分段读取。源码桌面入口检查启动、数据目录、网页和健康接口；实际桌面 EXE 额外完成 MP3/静音，并验证其与原视频时长差小于 1 秒。

冻结桌面包使用仅含 Windows System32 的 PATH，FFmpeg、ffprobe、Node 均从包内找到。工作子进程分发及含中文、空格的数据目录均通过。此项不等同于干净 Windows 虚拟机验收。

浏览器已验证错误密钥提示、正确密钥登录、服务连接状态、服务器模式标识及退出回到登录页。截图位于 `validation_modes/server-browser.png`。

本轮验收发现并修复了 Windows 页面读取进度文件时，下载结束清理异常覆盖成功结果的问题；清理不会再阻断存储预算释放，短暂占用的附属文件留给过期清理。

原有 TikTok、Reddit 等平台解析器和安全 HTTP 实现未改动，保留此前修复。

## 交付物与范围

- Windows ZIP：`dist/Freddeazy-Windows-x64.zip`
- SHA-256：`69c4d3ed8e2463ec89f8b37725a409c7f95335351e7499af048d9ea052e279eb`
- 原始运行报告：`validation_modes/report.json`（本机验收资料，不进入仓库）。
- 详细服务日志及实际下载文件：`validation_modes/`。
- 本机 Cookie、视频、构建依赖和产物均已排除出 Git 上传内容。
- 未配置公开软件下载链接，静态官网仍为未发布状态。
- 服务器模式已在当前 Windows 机器实际启动并完成登录和下载；没有执行公网部署。
- 当前机器没有 Docker，未实际构建镜像或启动容器。Docker/Compose 已接入同一服务器入口和持久数据卷，仍需在具备 Docker 的目标环境验收。

运行报告反映公开样本在本次环境中的结果，不表示全部平台或全部链接均可用。
