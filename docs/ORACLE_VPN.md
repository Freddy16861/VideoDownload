# WireGuard VPN WireGuard 隔离部署

此模式将 Freddeazy 和它的工作进程、Chromium 放入 `freddeazy-vpn` 网络命名空间。
WireGuard 网卡在主机创建，UDP 加密连接保留主机路由；网卡移入命名空间后，应用新建的公网连接只走 WireGuard。命名空间没有通往主机的普通网卡或备用直连默认路由。

`freddeazy.socket` 在主机持有 `127.0.0.1:8625` 监听 socket，通过 systemd socket activation 将文件描述符交给命名空间内的非特权应用。已有 Nginx、SSH、FreMover 和更新器仍使用主机网络。内网地址校验、安全 DNS、访客隔离和配额保持启用。

## 前提与配置

- Ubuntu ARM64，已安装 `wireguard-tools`；内核支持 WireGuard。
- WireGuard VPN 账户：VPN → Manual setup → Desktop or mobile → WireGuard，创建 VPS 专用密钥，下载节点 `.conf`。
- 配置暂存到 `/home/ubuntu/freddeazy/shared/wg-vpn.conf`，权限 600；安装后正式配置是 `/etc/wireguard/freddeazy.conf`，root:root、600。配置和密钥禁止提交或展示在视频中。
- 更新器的 `config.json` 增加 `"serviceScope":"system"`，默认缺省仍为原用户服务。

## 首次迁移顺序

1. 提交、推送 socket-aware 的应用启动器与更新器，先用原用户服务完成一次正常代码更新。
2. 检查管理员部署状态空闲，为原用户服务、`config.json`、更新器保留备份。
3. 以 root 执行发布目录 `deploy/oracle/install-vpn.sh`。它安装 root 所有的网络脚本、三个固定 systemd 单元、仅允许控制本项目服务的 sudoers。脚本不修改主机默认路由，不自动关闭旧服务。
4. 停止原用户 `freddeazy.service` 并 disable，设置部署配置 `serviceScope=system`，然后启动系统级 `freddeazy.service`。同名服务处于不同 manager，命令不能混用。
5. 内部及公网健康、SHA、VPN 出口、真实下载通过后，enable 系统级应用服务。其 Requires 拉起监听 socket 和 VPN 网络；停止应用时 PartOf 同步停止监听，避免请求再次触发已停止应用。
6. 检查网络命名空间中应用的 UID 为 ubuntu，默认路由只含 WireGuard，配置权限为 600，并验证本机管理 bat 的冷启动、重复启动、停止、重复停止、同版本更新。

## 日常命令

```bash
sudo systemctl status freddeazy.service freddeazy.socket freddeazy-vpn.service
sudo ip netns exec freddeazy-vpn wg show fdzwg latest-handshakes
sudo ip -n freddeazy-vpn route
curl -fsS https://fredeazy.freclcly.cn/api/health
```

不要在截图中执行会显示完整接口私钥的 `wg showconf`。`wg show` 的公钥不是登录密码，但公开视频同样应遵循最少展示原则。

## 回退与故障

- 新版本更新失败仍使用事务记录恢复代码；只有支持 socket activation 的发布版可在此模式回退。更新器会在停服务前拒绝回退到没有该能力的旧版。
- 首次迁移失败：停止系统应用和 socket，恢复备份的用户更新器与 `config.json`，重新 enable/start 用户服务。原服务模板和 release/data 均保留；必要时等待旧监听连接释放后重试。
- 迁移到旧的直连基础设施会恢复原出口，也会恢复原平台访问限制。
- 更换节点前先停止应用，再停止 VPN 网络，安全替换 root 配置，重启并重新测平台；不要在线重复执行网络 `up`。
- VPN 节点可变，握手成功和解析成功不代表完整下载成功。验收需实际传输、FFmpeg 解码、音轨验证，平台可用性以当前测量为准。
- 本地和桌面默认仍使用原启动方式；systemd socket 环境仅在 LISTEN_PID 精确匹配当前进程且只有一个监听 descriptor 时使用。
