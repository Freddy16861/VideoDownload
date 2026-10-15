# 国内平台继续排查记录

2026-10-12。此前只用一轮失败样本就停止验收，依据不足。本轮已增加公开样本并区分实际响应。

## 抖音上游方案验证

本地 Douyin_TikTok_Download_API 5.1.3 的 NativeSigner、参数构造和补充网页签名确实可以独立导入，不必为验证算法启动数据库或 Redis。测试使用独立匿名 Chrome 会话，没有读取用户浏览器配置或登录 Cookie；匿名 Cookie 只放在临时目录，结束删除。

本次访客会话取得 __ac_nonce、__ac_signature、__ac_referer、s_v_web_id，没有 UIFID / UIFID_TEMP。调用原仓库 A-Bogus 后访问 aweme/detail，实际收到 HTTP 403：Blocked by ArgusSecurityPlugin Uifid Not Found。

因此已确认签名模块可复用，但本环境此次访客身份获取未成功。该独立验证尚未变成生产抖音适配器，不能宣称抖音下载通过。后续要接上有效身份获取和生命周期，再验证真实媒体；不能用随意伪造 UIFID 或仅仅输出签名冒充成功。

## 快手已确认并修复的代码缺口

现有适配器只读取桌面状态，遗漏移动分享页 window.INIT_STATE。移动页的内部 photoId 为数字，URL 的分享 ID 保存在 share_info，需要精确匹配，否则漏掉目标或误取推荐。

已补移动状态解析、目标 ID 匹配、mainMvUrls 视频候选及图集解析。新增两项回归，当前共 45 项通过。

真实 HTTP 服务从公开链接 https://v.m.chenzhongtech.com/fw/photo/3xbr5pi8hxi4e6s 解析并下载全部 4 张图片，均经 ffprobe 检查为 1080×1440，大小为 122594、125829、126656、172121 字节。记录见 ACCEPTANCE_DOMESTIC.json。这是一个图集样本通过，不是快手视频或长期稳定性通过。

## 小红书实际响应

三个新的公开短链返回平台限制代码 300031；另两个公开笔记分享地址进入登录页。已保留 DOMESTIC_DIAGNOSIS.json、validation_pages/sample-responses.json。不能仅凭这些响应认定笔记被删除，也不能认定代码一定正确；当前匿名访问未得到目标媒体，尚需继续处理访问条件及有效样本验收。

## Cobalt 与国内引擎的范围

Cobalt 的官方 service-config 中没有抖音、小红书、快手；其 TikTok 模块不等于抖音模块。Douyin_TikTok_Download_API 当前的两个平台是抖音与 TikTok，不能用它替代小红书或快手适配。

四个平台此前通过的 ACCEPTANCE_HTTP.json 保持原始证据，不混入本轮图集结果。用户使用的 8030 服务尚未重启加载本轮快手变更；本轮验收启动并关闭了独立服务。
