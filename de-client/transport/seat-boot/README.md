# 已登记员工的开机网络准备（单席位、二层直连试点）

本组件属于 DE-Client Linux 宿主。它解决的是机器冷启动时 `/run/netns` 里的临时网络句柄已经丢失，不能简单依靠 `systemctl enable` 恢复员工的问题。它不签发员工、不配对设备、不轮换凭据、不部署到远程服务器。两个已有试点 `.deb` 和两份签名 ZIP 均不在这里改包。

## 先明确部署现场是否适用

- 仅支持 Ubuntu 24.04、Python 3.12、systemd、util-linux、iproute2，以及内核 MACVLAN。运维须独立登记并预留一块专用的二层接口（`deuplink` 加一至两位数字）；接口必须处于 UP、载波就绪、MAC 匹配、未加入 bridge/bond，无 IPv4、无全局 IPv6、无默认路由。**不要改名或接管开发机、客户机的管理网卡。** 缺设备或载波最多等待 12 秒；身份错误直接拒绝。
- 本试点要求 IM 位于该接口可直达的二层网络，登记一个不冲突的 IPv4 源地址。交换机须允许额外的本地管理 MAC。不支持公共云防 MAC 欺骗环境、跨路由网关、DHCP 地址漂移或任意站点网络，不会自动调整宿主策略来迁就它们。
- 原员工包及 IM 包须已安装；独立审批、签名发布快照、设备引导、IM 绑定与 CA 已由管理员就绪。安全输入丢失或互不匹配时宁可不启动，不从安装包自举信任。

## 产品文件与依赖关系

| 源文件 | 在受控席位的目标 |
|---|---|
| `prepare.py` | `/usr/libexec/weyai-de-seat/prepare.py` |
| `weyai-de-seat-network.service` | `/usr/lib/systemd/system/weyai-de-seat-network.service` |
| `worker.conf` | `/usr/lib/systemd/system/weyai-de-worker.service.d/20-seat-network.conf` |
| `socket.conf` | `/usr/lib/systemd/system/weyai-de-im-link.socket.d/20-seat-network.conf` |
| `link.conf` | `/usr/lib/systemd/system/weyai-de-im-link.service.d/20-seat-network.conf` |

文件应由独立受信的安装流程以 root 所有、不可组写的方式交付；不要把 Python 文件/根权限启动脚本放入可写的租户包。上述是新启动策略源件，**不是**现有 `weyai-de-im-link_0.1.0~pilot1-1_amd64.deb` 中的文件。原员工及监听单元需先经管理员显式选择随系统启动。准备服务不单独启用，员工、监听和连接服务均 `Requires` 且 `After` 它；员工还依赖监听。不能用手工启动顺序代替这组依赖，也不能因缺少文件就跳过准备步骤。

持久登记 `/etc/weyai-de/seat-network.json` 必须是 root 所有的常规文件、`0600`，父目录不得被非受信身份修改。仅包含 `release`（已批发布 SHA-256）、`parent`（专用接口名）、`parent_mac`（登记 MAC）、`source`（预留 IPv4）、`endpoint`（与该员工 IM 绑定的 IP 完全一致）。此文件不收设备令牌、私钥、模型 Key 或命令。不向聊天或日志复制设备引导文件。

开机先由原宿主发布工具校验批准、目标与两份签名及实际文件，再核设备令牌摘要、IM 地址与 CA。准备程序创建两个全新网络空间：员工只开 `lo`；另一个只为新建的私有模式 MACVLAN 配置源地址和到登记 IM 的 IPv4 `/32` 路由，没有 IPv4 默认路由。程序不改父接口地址或链路状态、不改宿主路由或防火墙、不打开转发。网络准备不证明远端身份，发送凭据前的 TLS 域名、CA 与证书固定校验仍由包内连接服务执行。登记源地址和上行标识未授权时禁止尝试实机运行。

只有两个新空间都验证完成才发布命名句柄。若同名句柄已存在，拒绝覆盖或接管；停止后不要直接重启准备服务、强删句柄或在线重配。此版本针对全新 `/run` 冷启动，不是网络热切换或自动重试系统。失败时看准备单元退出、员工及连接 PID、监听表和 IM 源站新心跳，不把数据库中上轮的 `online` 当作本轮成功。
