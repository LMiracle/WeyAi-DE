# 企业 IM 连接附加包｜Ubuntu 24.04 amd64 单席位试点

本包只安装 IM 连接程序、两个 systemd 单元和本说明。它与 `weyai-de-worker-host (= 0.1.0~pilot1-1)` 配套使用，不代替员工、DSH 或其发布授权。首次安装不启动、不启用、不配对，不修改员工配置；同版本重装也不会重启正在运行的服务。本包不含凭据、租户资料、模型、SSH 设置、网络配置或程序安装钩子。

**先核发行来源，再安装。** 本地试点 `.deb` 未接入生产签名仓库；从独立可信发行记录核对文件名、版本和完整 SHA-256。未核验来源、原宿主依赖未满足、目标机未经批准时停下。不得靠 `--force-depends` 或以相邻校验文件代替授权。不要在开发机或客户机上照抄以下操作。

**仅在获批的测试席位：**

1. 先完成宿主安装、签名员工/运行时发布和目标登记。通过包管理器安装此附加包；用 `dpkg-query -W weyai-de-im-link` 检查版本，用 `dpkg -V weyai-de-im-link` 验文件。首次 `systemctl is-enabled weyai-de-im-link.socket` 应为 `disabled`，`.service` 是由 socket 激活的静态单元。遇到这两个单元曾被手工安装或现有进程已在提供服务的主机，先人工核对并安排变更，不以覆盖旧文件冒充迁移。
2. 启用前，受信运维独立预置员工和 IM 出站两个隔离网络、已发布版本、设备登记、绑定文件和受信 CA。`/etc/weyai-de` 由 root 所有、模式 `0700`；`im-link.json` 与 `employee.boot.jsonl` 模式 `0600`。不要把配置加入安装包、日志或聊天。
3. `systemctl daemon-reload` 后，由管理员显式启用并启动 `weyai-de-im-link.socket`，再启动 `weyai-de-worker.service`。不要直接启动 IM 连接 `.service`。员工触发后，核对登记的租户、员工、设备、最新心跳和 IM 源站，而不只看 systemctl 显示 active。
4. 本包不负责重建 `/run/netns/weyai-de` 和 `/run/netns/weyai-de-im-egress`。没有可信的开机网络准备和依赖顺序时，**不能据此承诺整机重启恢复**。停用已有席位须由运维先停员工，再停 socket 和连接进程，并另行处理设备撤权、持久启用设置和业务数据保留；单纯停进程不等于撤权。
