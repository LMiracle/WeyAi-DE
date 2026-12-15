# DE-Server：整包发布批准与安装回执（T06/T07）

本模块处理发布，不转发 IM 或模型流量。一次批准锁定 `org_id` 所属员工、主机/实例、主机登记的传输身份、配置版本/审批摘要、模型路由引用、运行时与员工包摘要、两个独立登记的信任根。它不修改、不重新签发原包。原有 T05 批准的是配置，本模块的发布批准须另做。只有可信控制面可以登记主机和供给目录；普通调用不传路径、主机地址、公钥或安装命令。

| 角色 / 动作 | 复核本企业候选与状态 | 以所见摘要批准 | 部署、对账 |
|---|---|---|---|
| 企业发布者 | 允许 | 允许，摘要变更拒绝 | 拒绝 |
| 本企业部署员 | 允许 | 拒绝 | 仅已批准的确切目标 |
| 本企业只读成员 | 允许 | 拒绝 | 拒绝 |
| 另一企业 | 不披露是否存在 | 不可见 | 不可见 |

先原子占用派发记录，再调用目标。失去确认、失败或进程中断后，都不自动重装；再次操作只从已登记目标读取原发布结果。接收端需要确证实际文件与版本，才记 `installed_verified`；此状态不等于员工已在 IM 上线。当前切片以本机断网 Linux 容器验证。SSH 主机认证、真实企业 IAM、独立主机部署及服务常驻不属于这轮测试证明。

## 指定员工的服务包升级

[本机独占席位的 CLI/API、执行顺序和回执](../../qa/validation/release-employee-upgrade/README.md)。独立批准，操作员不输入命令或目标路径。

## 拒绝回执丢失后核对

使用专门的[恢复装配与 `--reconcile` 入口](../../qa/validation/release-refusal-reconcile/README.md)，只核原批准和目标拒绝，不发启动帧；无证据保持待核。

## 启动已派发但目标拒绝

[宿主侧最后核对、写者排斥与拒绝回执](../../qa/validation/release-target-scope/README.md)。`target_scope_changed` 仍有真实派发记录，不能计作“未派发”。

## 批准后的资料变化

[第二笔业务变化的实际拒绝与审计](../../qa/validation/release-scope-drift/README.md)：确定的派发前变化使原决策进入 `scope_changed`；数据回到原值也不恢复旧批准。不可把不可达或已派发未知混作此终态。

## 核实保留范围后才允许派发

[实装 v2 与可信资料范围的严格装配及验收](../../qa/validation/release-v2-dispatch/README.md)：`configure_verified_seat_trial` 在试运行批准中同时固定安装和资料状态，默认不激活。

## 从已安装发行生成观察器基线

[严格 v2 登记、所需信任源及验收](../../qa/validation/release-installed-baseline/README.md)。从已核实安装回执和当前实际文件派生 previous，申请方不能指定其内容；不启动程序。

## 固定本机观察器（隔离试点）

[本机继承通道、安装目录约束、只读复核及漂移实测](../../qa/validation/release-local-observer/README.md)。需要受信主管独立登记，默认不启用。

## 可选的离线升级试运行

[部署员 CLI、现有 release API、独立审批和只读对账](../../qa/validation/release-offline-trial/README.md)。普通 deploy 的安装授权不授予试运行；默认不装配此通道，更不激活员工。

## 运行与接口

项目根执行 `python -I -B -X utf8 qa/validation/server-release/test_gate.py -v`（SQLite 事务和权限）以及 `python -I -B -X utf8 qa/validation/server-release/run.py`（完整本地演示）。后者需既有测试制品、Windows Python 的 `cryptography`、Docker Desktop 本机 `desktop-linux` 上已缓存的固定镜像；不拉镜像。每轮创建且只清理自己带标签的测试容器，不修改原证据。测试只监听 `127.0.0.1` 的临时端口。`catalog.py` 读取独立公钥、已批准的 T05 SQLite 配置和两份 ZIP；`ledger.py` 管本企业发布摘要和一次派发；`control.py` 提供 HTTP 路由；`local_seat.py` 只支持按完整容器 ID 的本地传输；`receiver.py` 在目标验证与安装。真实场景需独立保护的登记、接收程序、安装目录和 IAM，不应开放 Docker socket 或把临时 token 当成产品登录。

- `GET /v1/employees/{employee}/release`：返回本企业候选、批准者、最近一次安装回执；不传 `org_id`，租户从可信身份解析器取得。
- `POST /v1/employees/{employee}/release/approve`：正文只能是 `{"digest":"<复核所见的64位小写摘要>"}`。不能直接指定路径、主机地址或命令。
- `POST /v1/employees/{employee}/release/deploy`：相同的正文。批准后仅首次可以发送；未知状态或已核实状态均只读检查该登记实例。确认目标内容、签名清单和实际版本后报告安装，不报告 IM 在线。若目标不可达，既有回执只代表上次观测，不能据此宣称当前健康。

[已验证的本地容器安装、丢回执恢复和独立回读](../../qa/evidence/verify13-server-release-d5260fe4235df04d/README.md)。

## T07：已登记目标的受限 SSH

Linux 控制服务可用 `ssh_seat.ssh_control(db, files, registration, peer, identity_file)` 装配上述相同审批 API；`Peer` 绑定明确的 IP、端口、非 root 部署账号、Ed25519 主机公钥以及从可信渠道登记的 `SHA256:` 指纹。发布摘要包含此登记的 `binding`；不是把网络地址或私钥交给管理 API。控制进程使用专用密钥文件、固定主机公钥、非交互认证，不沿用人类 SSH 配置、个人 agent、首次连接自动信任或其他部署账号。部署密钥只归控制服务账号可读，路径应为无特殊字符的受控路径，不能位于业务用户可替换的目录。主机或登记变化不复用旧批准；当前没有带未决部署记录的主机原地换绑功能。

**主机准备是运维边界，不是员工的权限。** 试验机需独立登记、专属非 root 接收账号、受保护的系统级强制入口 `ssh_gateway.py`，禁止交互 shell、PTY、转发及用户启动脚本。`/opt/weyai-de/trusted` 与各级祖先须由管理员保护，放置固定接收程序、安装器、员工登记与两份独立公钥；唯一可写安装目录为该席位的 `/var/lib/weyai-de/seat`（系统临时文件另计）。部署密钥与员工运行身份分开，不要把管理端的部署私钥分发到员工机器。不得把开发机或测试夹具中的密钥作为真实登记。正常部署先读对端登记和公钥，对比通过且席位为空才上传；目标不接受来自调用者的路径、任意命令或脚本。上传/安装中断且状态未知时保持待核对，不自动重发或清空目标。

[真实 SSH、HTTP 审批和非 root 安装的隔离联验](../../qa/evidence/verify13-ssh-release-1b2d216b31233c33/README.md)。部署动作不启动系统服务、不签发 IM 身份。已有单独的只读 `GET /v1/employees/{employee}/release/presence`：控制服务通过可信登记注入 `computer`，调用者不能指定设备、地址或命令；已确认安装后才经 SSH 查询当前员工，无法证实时返回 `im_online: null`。此查询不更改任何安装状态。[员工常驻、管理端回读及同轮业务实测](../../de-client/service/README.md)。
