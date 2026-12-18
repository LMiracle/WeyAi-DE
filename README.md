# WeyAi-DE 数字员工平台

> [v2.0 集中验收路线](deploy/enterprise20/ROADMAP.md) · [离线演练说明](deploy/enterprise20/OFFLINE.md) · 当前为内部候选，不是生产发布。

> [Cumora 原客户端源码审查与最小改造路径](de-im/enterprise16/Cumora-client-review.md)（方案评审，尚未切换客户端）

> 2026-12-16 技术方案修订：[DE-Client 与 WeyAi 3 的执行边界](de-client/architecture/runtime-v16.md)。v1.6 优先验证同源 DSH `sdk-preset` / `standard` 无界面运行包，再接 IM 和企业管控。当前 Python Worker 不是 DSH 验收版；旧试点与下文旧版本基线仅作历史记录。

一个 DE-Client Agent 只代表本企业的一名数字员工。管理员用 DE-Server 配置并部署它；用户像和同事聊天一样在 DE-IM 发消息，员工根据上下文回复、使用获准工具、询问负责人或反馈结果。DE-Server 不转发日常对话。 **首期 DE-IM 选定自托管 Cumora；Zulip 仅保留为备选，不并行开发。**

**v1.0 本机三端试用：已通过用户人工验收。** 本仓库提供源码，不包含本机配置、第三方运行缓存、内部文档、验证回执及 `dist/` 成品。下列试用链接面向已有本地构建的工作区，不是开箱即用的发行包。

**已有试用包：** 双击 [Start.cmd](dist/Pilot-v1-58fd7ab8/Start.cmd)，要用在线大模型请**输入 3 再回车**，无需 Ollama。若没有已展开的目录，将[同版 ZIP](dist/WeyAi-DE-v1.0-pilot-58fd7ab8478a5318.zip)完整解压到项目 `WeyAi-DE\dist` 下的新空目录。只开一场，保持命令窗口开启。[操作卡](deploy/pilot-suite/试用操作卡.md) · [实测记录与限制](qa/validation/pilot-online/README.md)。

1. **部署销售。** DE-Server 选 `A-sales`，修改显示名，保留 `A-backup` 和 `A-test-linux`。保存草稿 → 冻结入职配置 → 批准本版用于本机试用 → 办理入职（部署并启用）。等 DE-Client 已核实在线。
2. **自由对话和任务。** 点「负责人 · 自由对话与任务」→ DE-IM 中的 `Agent A-sales`。自己输入文字，可以写作、追问、改写、翻译、总结。模式 3 使用项目已有配置，负责人当前消息、最近最多四组已确认问答及角色提示发往 `api.weytoken.com` 的 `gpt-6.2-sol`。每场最多 4 次，可能计费，失败不重试。不要输入真实客户资料或密钥。在线模式不查表、不执行电脑命令、不外发邮件。
3. **离职。** 管理台办理离职，核对进程、设备、IM 身份、历史、工作区和安装六项。历史本场可读，旧页不可发。回到命令窗口按 Enter，等 `PILOT_RESULT 0`，勿直接关窗口。

**本机模式。** 直接回车或输入 1 使用本机 Qwen，可查授权样例表、维护和离职。输入 2 试双岗协作，分别部署销售和财务后进群，销售私聊仅限问候。两种本机模式均不自动转云端，需 Ollama `qwen2.5:1.5b`，小模型可能漏写细节。各模式不共享员工和历史。

本机需既有 WSL、Python、Node 和 Chrome。每场最长约 30 分钟，每条最多 800 字符。在线每场最多 4 条；本地两成员合计最多 32 条，模式 1 模型通道最多 64 次请求，查表可能占两次。本包仅供开发机试用。

**其他入口（保留作历史对照，不要求单独验收）**

**保留版：v0.2 销售与财务群协作（可交互）。** Windows 双击 [start-team.cmd](de-server/start-team.cmd)，按[试用卡](de-server/team/试用操作卡.md)分别办理销售、财务入职。两人在线后从管理页进入「销售与财务协作」群，发「销售和财务，请分别统计本周销售额和退款额。」应看到两人分别引用同一原问答 230 元和 30 元。本机固定样例周和本地 Ollama；回到命令窗口按 Enter 停止。[验证记录](qa/validation/team-v02/README.md)。

**保留版：v0.1 销售办事（可交互，待你验证）。** Windows 双击 [start-sales.cmd](de-server/start-sales.cmd)，按[试用操作卡](de-server/sales/试用操作卡.md)入职。员工在线后，从管理页分别进入负责人、同事的原版 Cumora 私聊。可查周报、追问区域，或验证缺少退款口径时员工找负责人、引用确认后回原私聊。使用本机 Ollama 和只读样例，回到命令窗口按 Enter 停止。**不要用历史 demo 入口。** [验证记录](qa/validation/sales-v01/README.md) · [原始回执](qa/validation/sales-v01/evidence/497e4ae3d2bfe8bb/receipt.json)。

**保留版：v0.1-rc1 单员工首问。** [启动 rc1](de-server/start-rc1.cmd) · [旧操作卡](de-server/rc1/试用操作卡.md) · [旧回执](qa/validation/rc1-first-chat/review.json)。以下为通用工作台及历史入口。

**企业租户与员工配置（开发主线）：** 双击 `de-server/start-tenant-console.cmd` → 选择企业、配置员工并冻结 → 运维授权目标版本 → 安装配置。已登记设备、普通成员入口及受限启动器的纯文本席位可继续点「启用员工」；只有实时核到同一版本和设备的心跳才提供聊天入口。[工作台操作说明](de-server/tenant/README.md)。安装配置不会自动创建 IM 账号，也不修改下方固定销售演示。

**当前技术评审说明（v1.1 · 2026-12-14）**：[打印 PDF](docs/review/2026-12-14/WeyAi-DE数字员工平台-技术评审说明书-v1.1.pdf) · [可批注 Word](docs/review/2026-12-14/WeyAi-DE数字员工平台-技术评审说明书-v1.1.docx) · [离线 HTML](docs/review/2026-12-14/WeyAi-DE数字员工平台-技术评审说明书-v1.1.html) · [可维护源稿](docs/review/2026-12-14/三端架构与交互.md)。聚焦 DE-Server、DE-Client、DE-IM（Server / Client）的选型、职责、交互、案例和发布缺口。

[历史版 v1.0 · 2026-12-11](docs/review/2026-12-11/WeyAi-DE数字员工平台-技术评审说明书-v1.0.pdf) 保留原评审时点的详细说明，不作当前进度入口。

**自由对话与离职（演示入口 18473）：** [操作卡](demo/销售员工自由对话与离职.md) · [实测与证据](docs/plans/自由对话与离职.md)。选择岗位后可在原版 Cumora 自由提问、追问；管理台确认离职后撤销该设备、清理 Agent 安装与工作区，企业历史仍可只读查看。

**三道合成题的入职演示（原入口 18467）：** [演示者操作卡](demo/现场入职演示.md) · [实施与验收范围](docs/plans/2026-12-11-现场入职演示.md)。从 DE-Server 待入职页开始，选本机 WSL 后入职，再进入原版 Cumora。该入口与下方离线联调版独立。

**旧的离线联调演示：** 双击 `demo/start.cmd` → 保存负责人、批准、部署 → 打开私聊问销售净额。按[一页操作卡](demo/README.md)可走完整流程；结束后双击 `demo/stop.cmd`。这是使用真实 Cumora、已安装 DSH 和只读周报工具的**离线联调版**，模型对端是脚本，不是客户安装包。

| 子项目 | 职责 |
| --- | --- |
| DE-Server | 管员工/负责人、岗位别名、允许的群和群内响应规则；签名发布、安装、升级及停用。 |
| DE-IM | 管企业成员、私聊及授权工作群、可见历史；群回复发布时核对消息是否已变化。 |
| DE-Client | 用专属身份直连 IM；私聊自然应答，群里按指向回应或让位；发送前读取变化、必要时修正草稿。 |

- [数字员工平台需求报告 v0.5](docs/数字员工平台需求报告.md)：**私聊和同群多员工协作都是 P0**。支持显式 @、按岗位点名、让位及过时回复拦截，不引入工单。
- [Zulip 与 Cumora 选型决定 v0.5](docs/Zulip与Cumora选型对比报告.md)：采用范围、未选 Zulip 的理由、组件证据、试点门槛及退出条件。

- [采用 Cumora 后可借鉴的 Zulip 设计](docs/采用Cumora后可借鉴的Zulip设计.md)：复用原生 IM 交互，分清首期约束、试点增强和不照搬的功能。

实测状态以[首期开发计划](docs/plans/2026-12-07-WeyAi-DE首期开发计划.md)为准。已验证受限私聊、真实 DSH 周报对话、独立 Web 双账号引用跳转，以及[只读销售工具](de-client/tools/weekly-sales/README.md)的授权检查与[真实模型自主调用](qa/spikes/weekly-tool-dsh/README.md)。另有[同轮私聊接入原生工具的验证](qa/evidence/t04-native-im-20261208-143618/README.md)：原生工具结果实际回到各自原消息；该轮模型使用本地测试响应。这些结果不代表正式发包安装、完整跨租户隔离或同群多员工写入验收通过。
