# 租户配置启动入口（限私聊纯文本）

[负责人读取规范化图片](../../qa/validation/tenant-member-image/README.md)单独关联当前 IM 原消息和规范化见证，不继承普通文件或原图权限，不改变聊天 worker。

[隔离宿主的单文件读取](../../qa/validation/tenant-member-file/README.md)：仅当当前负责人权限与指定附件的独立许可同时满足，才输出文件。不改变聊天执行器的权限。

[按原消息定向读历史](../../qa/validation/tenant-prior-turn/README.md)是独立只读进程；不经聊天 worker，不提供原始日志、系统提示或工具记录。

[正常私聊的归档规则、容量、重启检查和离职清理](../../qa/validation/tenant-retained-turn/README.md)：聊天确认后持久化指定回合，不持久化整个临时 home。

`tenant_worker.py` 是新增的受限员工入口，不修改旧 sales 运行包。业务租户不是 Cumora companyId：向 IM 发送的是已签配置的 `workspace`，模型 session 则按业务租户、员工、房间隔离。只有当前版本的目标、修订、摘要和独立登记的发布公钥匹配，且实际受限 DSH 三个载荷通过哈希核对，才尝试认证设备。`SOUL.md`、`AGENT.md`、红线说明及姓名按同份已签配置构成模型 persona。种子记忆和凭据不作为模型输入。暂不支持群、插件、技能；选用了这些能力的配置拒绝启动，不假装已授权。

`tenant_launch.py` 是 Linux 现场运维前台入口，不是开放给网页的 root 命令。需要已准备的私有回环网络空间及受信 IM、模型回环端点；不自动改系统网络、不创建账号或配对。可信 root 管理的 `/usr/lib/weyai-de/tenant-service/` 应含 tenant_worker.py、retained_turn.py、tenant_profile_receiver.py、employee.py 和 engine.py；`/opt/weyai-de/tenant-runtime/active` 仅投影已核的固定 DSH 文件。运维元数据文件 `/etc/weyai-de/tenant-runtime/<hash>.json` 按 `[企业ID,员工ID]` 的紧凑 UTF-8 JSON 计算 SHA256；字段为 target、revision、digest、public、computer、room、im_base、model_base、user，权限 0600，所有祖先须受 root 保护。不要把密钥放进该文件；设备凭据通过受保护的 stdin 提供。模型端点不是直接外网地址。新宿主前台启动接口：`tenant_launch.py <企业ID> <员工ID>`，不注册或启动全局 systemd 服务。

员工将已安装版本从只读 `/profile-slot` 载入，使用 `/state` 的本地账本防止同一原消息重复执行。在 Cumora 回读专属分配、whoami、绑定的设备/工作区、私聊成员和负责人，并由原生唤醒流确认 ready、心跳获确认后才发出 ready。在线探测是主动读取该进程拥有的 Unix socket，不从旧安装回执推断在线。该路径面向单个受护席位，目录/Unix 用户与运维登记属于可信边界；不声称同 Linux 用户对抗性隔离或即时离线撤销。

## 工作台启用与目标侧授权

运维先在该员工已有的私有回环网络命名空间中准备启动 broker。它使用同一 root 管理的元数据、固定路径 `/usr/lib/weyai-de/tenant-service/tenant_launch.py` 与同目录的 `tenant_activation.py`。只在这里额外保管 `/etc/weyai-de/tenant-runtime/<hash>.device`（单一已配对设备凭据、root:0600），不将其写入 ZIP、工作台或 shell 参数。`/run/weyai-de/activate/` 由 root 管理、席位用户可遍历不可写；需让该目录也对接收器可见。不得把项目源码目录当成可用 root 身份直接运行的可信安装目录。运维在受保护的已安装目录调用 `/usr/bin/python3 -IB /usr/lib/weyai-de/tenant-service/tenant_activation.py <企业ID> <员工ID>`；它只监听本员工的 Unix socket，并不会直接启动 DSH 或连接模型。

工作台管理员点击启用时，服务端以当前企业的签名根签发短时动作票据，绑定当前冻结版本、目标、独占设备和房间；非 root 接收器确认生效版本后才交给该 broker。broker 核对对端用户和签名，将请求编号落下后仅启动一次。只有员工回读配置、验证原生设备并有实时心跳，工作台才能开放 IM；启用回执不能证明已经在线。若是确定尚未连接启动器，可就绪后人工点击；启动结果不明则只读核对，不自动重发。重启服务、轮换账号及定向离职属于独立生命周期操作，不要清空账本以绕过未决状态。停止前台 broker 会终止它管理的运行进程，但不会代替设备撤销或离职清理。

企业工作台另用受信操作员 CLI 将当前冻结版本绑定到普通 Cumora 成员入口：`manage.py register-chat <企业ID> <员工ID> <版本摘要> <设备ID> <房间ID> <普通成员Web源>`。不能登记带凭据或带路径的 URL。页面的“核对员工在线状态”按该版本实时检查；点击“进入企业 Cumora”时再核一次。打开的是已登记普通成员 Web 首页，没有单点登录或绕过 IM 的成员权限；没在运行、版本不匹配、权限无法证实或入口没登记均不放行。
