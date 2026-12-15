# WeyAi-DE 单群成员核对：Linux 试点安装说明

此包只交付本机受信席位的程序和静态资源，不是完整数字员工平台、DSH 运行包或客户生产发布。适用本地隔离的 Ubuntu amd64；需要发行版 Python 3.11+、python3-cryptography、支持 `--ro-bind-fd` 的 bubblewrap 和 util-linux。只读群核对不调用 Node、Docker 或模型。不要用此包在 Linux 上接替完整发布管理器、签名器或 Windows WSL 部署器。

1. 在批准的空试点目标先核对独立交付的 SHA-256。`dpkg-deb -I PACKAGE.deb` 查看元数据，`dpkg-deb -c PACKAGE.deb` 查看文件。SHA-256 不是发行者数字签名。
试点服务包 `0.1.0~pilot1-2` 在启动前核对既有工作区。旧库缺少受支持的留存结构、已确认记录不完整或归属不匹配时，保持停止，返回 `WORKSPACE_UNCONFIRMED`；不要删库重试。应保留原件，另行核对升级兼容性。服务包不提供 DSH 或切换授权。

2. 确认系统依赖已由管理员供应，用 `sudo dpkg -i ./PACKAGE.deb` 安装。包不含维护脚本、systemd 单元、账号、环境文件、设备密钥、控制数据库或员工配置；安装不会领取凭据、配对、监听、打开浏览器或启用会话。
3. `dpkg-query -W -f='${Status} ${Version}\n' weyai-de-group-console` 查安装状态；`cd / && sha256sum -c /usr/share/doc/weyai-de-group-console/payload.sha256` 对照载荷。检查整个包须使用独立可信渠道交付的包摘要。
4. 只有需要启动已预配的单席位时，才由受信 Linux 宿主在**独立、只有回环的网络空间**调用 `/usr/bin/python3 -IB /usr/lib/weyai-de/tenant-service/tenant_group_launch.py TENANT EMPLOYEE`。stdout 必须接仅操作员可读的私有管道，不能重定向到日志。原部署登记、只读安装槽、本次启动代次许可、设备身份、独立执行和管理账号及已有控制库须由运维另行批准；程序包不创建它们。
5. 对应 DE-IM 需固定兼容版本和已另行批准的成员读取补丁；包中文档区的 patch 与锁文件只供核对，安装不会修改 Cumora。已在群不代表允许群发言。此包没有自动升级、客户验收或生产签发承诺。
   `manage.py offline-trial` 只提供发布服务的本机客户端。需要运维另行装配有受限试运行观察器的发布 API；默认查询不派发，不启动员工。安装本包不会提供主机代理、开机命令或发布人登录凭证。
6. 可选的 `prior_turn.py` 是私有的单回合查证入口，不自动接入聊天或开放端口。受信宿主只读投影当前员工 `/profile-slot`、`/state`、`/svc` 及根持有的 `/registration.json`；仅在对应隔离 IM 已应用另行批准的 `member-retained-dm-read.patch` 后可用。负责人凭证只从私有 stdin 传入，stdout 含经授权的历史文本，不进日志。未装补丁时拒绝，无管理员后备路径。
