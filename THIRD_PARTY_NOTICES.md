# 第三方方案参考

抖音移动 Feed 端点及 App User-Agent 参考 ucmao/media-parser 的公开协议实现：
https://github.com/ucmao/media-parser/blob/main/src/parsers/douyin_parser.py

Copyright (c) 2025-2026 ucmao。MIT License，完整许可证保存于 licenses/media-parser-MIT.txt。

本项目没有复制其完整服务；实际请求使用 Freddeazy 的地址、DNS和重定向校验、证书验证及资源限制。快手移动/桌面路由兼容参考同仓库公开说明，并保留本项目的精确内容匹配与下载管理。

其他候选项目仅作为研究资料列于 docs/reports/GITHUB_SOLUTIONS.md，不表示已运行或获得其所有功能。


## Windows 便携包组件

打包版包含 Python 运行时和已安装依赖，相关许可证/metadata 随 PyInstaller 包保留。
Node.js 使用构建机版本对应的上游 LICENSE，见 licenses/Node-LICENSE.txt（包含其捆绑依赖）。
Playwright for Python（Apache-2.0，含其 Node 驱动）用于在抖音访客接口失效时驱动用户本机已安装的 Edge/Chrome；不打包任何浏览器，许可证随 metadata 保留。
FFmpeg/ffprobe 使用构建机的二进制，版本、配置、哈希及许可证类型见包根 COMPONENTS.txt。当前验证构建启用了 GPLv3，完整 GPL 文本见 licenses/GPL-3.0.txt。
当前仅交付本地预发布验证包；公开提供二进制前，需要提供该精确 FFmpeg 构建及依赖的完整对应源代码与构建脚本。
官网没有配置发布 URL，构建脚本不会自动上传或对外分发软件。
