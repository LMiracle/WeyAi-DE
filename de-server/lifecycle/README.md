# 离线签名配置与实例租约（Linux 本地入口）

[成功升级分项：候选数据读回与一次在线答复分别取证](../../qa/validation/tenant-upgrade-readiness/README.md)；`upgrade_acceptance.assess` 仅归纳受信观察结果，不授予启用或升级权限。

[同席位综合回退判定及证据](../../qa/validation/tenant-combined-rollback/README.md)。只能证明离线恢复观察，不授予启动/还原权限。

这是数据配置包的接收端和一个本地签发器。**不是** DSH 安装包、SSH Runner、IM 认证端或远程管理服务。没有监听端口，不运行包内代码，不安装软件，不读环境凭据。`check` 的成功只表示「这个配置此刻通过本地检查」，不是会话令牌、实际发言回执或网络授权。

## 受控换机意图（可选试点）

[控制模块与原生 CAS/回执验收](../../qa/validation/tenant-handoff-intent/README.md)。准备、提交、核对分开；签发成功本身不等于 IM 已改。

## 原生 IM 边界

[定向移交的租约与凭据实测](../../qa/validation/tenant-handoff-credential/README.md)区分本地签发、新旧设备身份和仍开着的销售订阅。签发成功本身不执行 IM 分配。

## 可重放

在 `WeyAi-DE/` 运行 `python -I -B qa/validation/lifecycle/run.py`。驱动使用本机 Docker Desktop 缓存镜像，离线以非 root 运行，在 tmpfs 生成独立的 Ed25519 测试密钥；不需要提供任何凭据。结果新建于 `qa/evidence/verify13-life-*/`，不覆盖其他轮次。参考[最终实测与逐项缺口](../../qa/evidence/verify13-life-20261208T101739Z-19ba84/README.md)。

## 本地 CLI 合同

`python3 -I -B de-server/lifecycle/lifecycle.py --help`。以下 `life` 代指这一固定命令；使用 Linux Python ≥3.9、SQLite 和 `/usr/bin/openssl`（实测 OpenSSL 3.2.2）。JSON 输入来自 stdin；stdout 为 JSON。业务拒绝退出 2，成功 0。路径均为可信本机操作员给定，**不要直接映射为 HTTP/聊天参数**。

|命令|输入 / 效果|
|---|---|
|`life authority-init REGISTRY`|一次性初始化唯一签发状态；目录已存在则拒绝。|
|`life enroll SEAT < enrollment.json`|一次性登记独立信任来源的 `{target,keys:{lease,release}}`。两把不同的验证公钥均为 Ed25519 原始 32 字节小写 hex，不从下载包取。|
|`life issue REGISTRY LEASE_KEYS TTL_MS < target.json`|以 `(tenant,employee)` 加事务锁，授权毫秒数从 1 至 300000，生成签名租约。上一代即使已申请撤销，未过期都不给下一代；并发只有一个领取成功。|
|`life seal RELEASE_KEYS EXPECTED_SHA256 < release.json`|独立发布者确认的**整份**发布正文摘要必须匹配；另重算其中六字段 T05 配置快照摘要；返回签名配置包。不是 Web 审批适配器。|
|`life activate SEAT < pair.json`|`{"lease":<签名租约>,"release":<签名配置包>}`。先验签、校验目标和代次、时间、序号、兼容性，再原子替换。相同序号只允许相同发布摘要。|
|`life check SEAT`|新开进程，在一个事务中重新验两份签名，回读配置版本、摘要、目标、检查与到期时刻；未启用、丢状态、退役、回拨或过期都拒绝。|
|`life revoke REGISTRY LEASE_KEYS GENERATION < target.json`|仅对当前确切目标与代次产生签名停用通知。生成通知 **不等于** 旧机已收到。|
|`life retire SEAT < notice.json`|在旧机独立核签、核目标并持久化最高退役代次，不动同机其他员工的槽。迟到的旧通知不能降低这个值。|

`target` 精确包含 `tenant,employee,host,instance,im` 五个稳定 ID。`release.json` 字段是 `type:"de-profile-release/1"`、`target`、`generation`、`sequence`、`config_revision`、`config_approval`、`config`（`employee,group,host,owner,rules,soul`）、`profile`（`version,data_schema`）。`version` 是三段数字的**配置版本**，不是 DSH 二进制版本；仅接受 `data_schema=1` 启用。签名封套是 `{body,signature}`，签名覆盖明确类型的 UTF-8 JSON，键排序、无空格、Unicode 不转义。可调用样例使用真正的 T05 已批 SQLite 行，见 [cases.py](../../qa/validation/lifecycle/cases.py) 的 `setUp`、`package` 和 `apply`。QA 为整份合成配置提供测试发布摘要，**只有六字段配置**来自已有浏览器审批，不能说整包已经过正式审批。

## 跟进数据迁移的旧版读回（隔离预检）

[格式判定、真实 lookup 和两种不兼容迁移](../../qa/validation/tenant-migration-reader/README.md)：查询成功不能覆盖不支持的格式声明，读取失败不回退到旧副本。

## 程序版本试运行（不激活员工）

[程序槽、两版 Linux DSH 实测和数据/撤权核对](../../qa/validation/tenant-program-rollback/README.md)。只作用于全新试验目录，不是生产服务启动命令。

## 跟进业务归档接收（隔离交接）

[独立登记、拒绝条件与预检挂载](../../qa/validation/tenant-snapshot-intake/README.md)。归档来源不是授权来源；交接结果不能覆盖活动库或激活员工。

## 跟进业务在线采集（只读源）

[固定源、WAL 读事务和单表重建](../../qa/validation/tenant-followup-snapshot/README.md)：归档及清单逐一核对；不复制控制台账，不授予恢复权。

## 跟进业务数据预检（只读试点）

[恢复边界、输入合同、真实读者与撤权验证](../../qa/validation/tenant-rollback-preflight/README.md)。`rollback_preflight.py` 不还原数据、不启动员工，也不能用业务快照覆盖控制锚点。

## 信任、恢复与上线边界

- 签发端分别读取约定文件 `LEASE_KEYS/lease.pem`、`RELEASE_KEYS/release.pem`。测试用临时未加密密钥；不提供生产密钥托管。实际签发需受保护的 KMS/角色审批与不可丢失的唯一租约台账。主机只有公钥，员工进程不可写入或替换主机登记、受信时钟和撤销状态。
- `SEAT` 和 `REGISTRY` 的 `anchor.sqlite` 是控制状态，**不是业务备份的一部分**；普通操作都用 `mode=rw`，丢失时不重建。不能用员工数据快照覆盖它，更不能从旧整盘快照恢复后直接启动。当前不抵抗主机管理员或整盘/时间同时回滚，不能证明跨主机时钟偏差下绝无双活；缺可信授时/硬件绑定/不可回退控制状态时不得现场启用。
- 业务数据位于另一个目录，生命周期程序不接受其路径，不打开记忆、会话或附件。只能对兼容的配置执行回退，做法是**重新批准更高序号**、引用旧配置版本；绝不把旧签名包重新设为当前版本。备份仅在验证驱动中演练，恢复到隔离副本，不覆盖升级后新增数据。未实现 DSH 的生产备份、迁移或应用层启动探活。
- `check` 之后再发 IM/调用模型仍存在检查与副作用之间的间隙。实际集成必须在 IM/模型/工具消费侧绑定同一企业、员工与代次，在副作用边界独立校验；并落实撤销投递、旧会话断开和经核验的机器身份，不能复用 CLI 的成功输出作为长期授权。当前无 IM/模型集成、不能签发客户部署许可。
