# 数字员工下发前选择 Repository 插件和技能（A 方案 · 本地联验）

## 入口与权责

管理员后台 → 选择企业 → 新建数字员工 → 能力配置。保留必备文件、搜索、任务清单和记忆能力，另设「插件」「技能」两个可检索列表，显示版本、来源、说明和兼容性提示。确认下发前列明最终清单。未选择仓库能力时沿用原入职路径，不影响已部署员工。

Repository 管审核、发布、上下架、可见范围与包内容。DE-Server 管企业绑定、适用性、选择和固定版本。DE-Node 负责传输和部署，DE-Client 在本员工隔离环境加载并回报实际状态。DE-IM 不承担安装。仓库不是每次对话的必经服务；不在 WeyAi 3 通用仓库引入数字员工业务。

## 授权与下发

复用当前登录的 DE 超管会话，使用所选企业既有 WeyToken 身份，仅用于仓库读取。服务端核对 Repository /api/v1/me 的用户 ID 和企业 ID 与 DE 已启用成员绑定，不按名称匹配。没有绑定、身份不匹配或凭据过期时不展示仓库资源。切换企业清除选择并拒绝旧响应。不复用模型 API Key、IM 会话、仓库管理 Cookie；访问凭据不写员工配置、日志、浏览器持久存储或节点任务。

固定 https://kb.weytoken.com/repository 。按 /api/v1/catalog 的 kind、搜索和分页获取可见项；详情和下载按已发布版本读取。下发时由服务端重新校验当前企业、权限、版本、摘要、依赖和 Headless 兼容性，拒绝客户端传包地址。已选版本不可用时不静默升级或漏装。不共享目录缓存。保留已安装版本，更新需显式操作。

按员工锁定 kind、name、version、sha256、来源与授权范围，区分期望清单和实际加载回执。仅允许经准入的 Linux Headless 插件及受支持的技能包；不运行安装脚本，不把桌面 UI 插件安装到员工容器。能力不能扩大模型、知识库、群聊和工作区权限。仓库技能与原有内置技能不可混选，模型限制保持不变。加载或校验失败不激活员工，允许修正后重试。

## 验收

在两个隔离企业分别验证可见列表、越权拒绝、切换清空、过期和下架。Chrome 实选插件和技能，检查下发前版本确认、节点安装、运行时实际调用与技能命中、重启后版本回读。篡改、桌面专用插件、重复提交和仓库不可用不得导致误装、半激活或影响旧员工。先本地验证，不变更生产授权。
## 目前支持范围与接入

DE-Server 挂载只读目录 `/run/de-repository/`，按 DE 企业 ID 单独提供 `<tenantId>.token`，仅服务 UID 可读。使用该企业有效的 WeyToken 访问令牌，不能使用模型密钥。凭据过期由运维轮换，不支持后台 OAuth 自助续期。当前企业须有启用成员绑定同一数字 WeyToken 组织 ID。DE_REPOSITORY_WORKER_IMAGE 设为经验证的支持此协议的员工镜像完整 ID，须与部署镜像一致；应先升级 Node 和 Worker。固定席位不开放。旧员工不自动安装或卸载。

管理员 → 新建数字员工 → 从企业仓库选择插件和技能。可同时选择不重复的工具声明包（一个包可组合两个工具）与最多 8 个不同名称的单文件技能，只允许最新已发布版本；序列化后的能力合计不超过 48 KiB。首版只接受无脚本、无依赖的声明包：package.json 的 dsh.bundle.patch 为 ./cordis.patch.yml，入口为以下精确结构（可附 LICENSE 和 README.md），engines.dsh 缺省或精确匹配 0.3.0-rc.2。仅挂载 SDK 内置编辑工具或文件展示工具（可在同一 insert 下追加第二行工具声明，id 为 tool-present、name 为 @deepseek-ai/dsh-tool-present），不执行第三方 JS。

```yaml
- insert:
    - id: tool-str-replace-editor
      name: '@deepseek-ai/dsh-tool-str-replace-editor'
```

技能只接受 `<name>/SKILL.md`，UTF-8、至多 12 KiB，头部 name 与包名一致，description 单行。外部模型必须已授权工作区，已通过隔离 HTTPS 模型服务联验，真实 MaaS 未验。下载压缩包及解压总量各不超过 256 KiB。DE-Server 校验并提取后经密封激活任务交付，节点比对 Worker 返回的摘要列表。已下发内容随现有员工工作区保留，无需每轮访问仓库。移除仓库令牌不等于卸载已下发版本。

## 管理后台绑定

企业能力仓库 → 验证并绑定 → 检查授权 → 新建数字员工。初始不绑定；每家企业的绑定版本和组织 ID 存在 org.sqlite 的 repo_bindings21，凭据以只读文件挂载，不写数据库。检查授权实时访问 /me。解除绑定不依赖旧凭据，阻止新下发及重试，不卸载已部署能力。授权文件轮换仍由运维执行，未实现 OAuth 续期。只接受平台管理会话，按企业作用域操作，过期 revision 拒绝。

## 本地证据

`dist/repo21/run4.log` SHA256 eca0c138fb8410055211bbb38aadacb230d853a71f77e6761ea4eb24b4a40524。Repository a9feb46 隔离实例、静态企业身份、临时 HTTPS、真实 Chrome、Node、Worker 及 DSH，模型提供脚本化工具请求。企业 7/8 隔离、跨企业入职拒绝、选择声明包与技能、重启前后实际调用与工作区文件回读、移除凭据后重试拒绝通过。生产授权和外部模型未验。`qa/validation/node20/repository21.py` 为定向 QA，依赖本机构建镜像、dist/repo21/de-node 及 RC.7 基线，不能用于生产。
### v2.1.0 多选联验

`dist/repo21/multi1.log` SHA256 4c6c214786145433feffb2d6d63f9a770dfdb449b8b5c9874a66745851a7660a。Chrome 验证并绑定、检查授权、切换企业后清空、选中 acme-editor / acme-present / weekly-report / daily-review，动态入职。移除授权文件后重试被拒，重启后同一员工重复执行，两轮均回读 skill、skill、str_replace_editor、present 及文件内容。已检查另一企业不受解绑定影响。模型以脚本指令触发工具，present 有调用记录，不代表 IM 文件下载。34 项服务端、38 项容器 Worker 回归通过。尚未上线，未实现存量员工能力变更、任意第三方代码执行、外部模型技能或自动 OAuth 续期。
### v2.1.0 在职变更（本地候选，非正式验收）

管理员 → 企业 → 员工 → 暂停 → 能力管理。允许移除、查询后添加或更新、载入上一版；应用后须等当前节点确认再手动恢复。仅管理会话可写；必须匹配租户、员工、镜像和能力版本；运行中、跨企业、过期版本拒绝。空清单可本地清除全部仓库能力；非空清单重新核验组织、上架状态和摘要。最近五条变更展示元数据，不返回技能正文。操作走密封 repoApply，Worker 校验暂停与版本，启动 SDK 自检后原子保存，节点核对摘要序列和新版本，Server 回执入账后方能恢复；回执不一致保持暂停待核实。配置回退不是自动故障回滚，不能恢复已下架的包。普通恢复不补执行暂停时的消息。

验证目录 `dist/repo21/change/`：
- `a1/result.log` 87ece0c4f847dfca41611b8466da7b2567a8bfb005987133e657e5c2f77a1e52：Chrome 4→2→载入上一版4，同一员工/容器/私聊/文件，重启后工具和文件回读成功。
- `a2`、`a3` 失败：脚本模型把历史探针当作当前任务，create 拒绝覆盖已有文件；未将回复或调用记录作为成功。改为识别当前私聊标记并排除 MemOS 通知。
- `a4/result.log` 14e838cf6cef43a5f43051c657007b050c341a3028ae4d39547f49d75bd74af8：Chrome 4→2，运行时不再提供 present，skill 与编辑工具仍在；Chrome 重新查询仓库添加两项，恢复后重启，两项技能和两项工具再次调用，文件内容匹配。与 a1 为不同隔离员工。
- `unit.log` 36 项；`worker.log` 38 项；`go.log` Linux PASS。测试使用静态企业身份和脚本模型。`repository-demo21.py` 为仅本机使用的临时交互入口，关闭专用窗口或 45 分钟后回收。
### v2.1.0 不同包版本升级与回退（新执行）

`py -3 -X utf8 -IBu qa/validation/node20/repository-version21.py`，`dist/repo21/change/version1/{start,result.log,finish}`，退出 0。日志 SHA256 `0211bd49c014b0f8bf879df49add89cb792d28cc76ee9eed00d419a0fd40db9b`。隔离项目 derc470cf058e47940，员工 e42b14e133c2c31d0a0c5，容器 f7459bac83db。入职后发布 acme-editor 和 weekly-report 1.1.0；Chrome 从 1.0.0 更新，两包摘要均改变，其余两项不变；文件回读 NEW-WEEKLY-110。新版仍在架时载入上一版，四项版本和摘要与入职一致，保持员工、原私聊和工作区。移除测试授权文件并重启后实际写回 REPO-SKILL-LOADED。三轮均核对两次 skill、编辑及展示工具调用。未验证任意第三方代码或真实模型，编辑器为 SDK 内置工具，变更的是声明包。已复核本次测试容器、网络和卷清理。未改动原交互环境。

### v2.1.0 变更故障与回执恢复（隔离环境，新执行）

`qa/validation/node20/repository-recovery21.py` → `dist/repo21/recovery/f1/{start,result.log,finish}`，退出 0。日志 SHA256 `5a7c29c1bfd416994a68642306242fb6433cc9e246654daa918305af8b667cd4`。服务端 a7758f665c1f、员工 5caef17b6bf3、节点 5f8cdc1915f9；三端协议需一起更新，未授权生产升级。

- 员工 ee73d971816097e84cf7a：阻止写入 control.tmp，Worker 回读持久化状态并重新加载原能力，Node 比对旧版本与完整摘要序列后签发 REPO_ROLLED_BACK。仅对应任务、节点、员工、分配及容器完全匹配时解除操作锁，不推进能力版本，不自动恢复运行。恢复员工后原两项技能和两项工具实际调用，文件内容匹配。
- 任务 f75391e07068faba1e354ad58ed32079：在 Server 事务层拒绝接收回执，Worker 已提交版本 1，而管理端显示版本 0、拒绝恢复。重启节点，恢复回执写入后只结算原任务，员工 control.json 摘要清单、版本及修改时间均未改变。随后恢复完整清单和运行，原 DM 及文件保留，重启后再次调用成功。未验证节点持久化卷丢失、Worker 响应本身丢失或磁盘损坏；无确定回执时按未知处理，继续暂停。
- `unit.log` 38 项、`worker.log` 38 项、`go.log` Linux PASS、Go vet 和 Chrome mock 通过。回滚提示未单独在 Chrome 点击验收。已回读本次测试资源无残留。身份和模型为隔离测试服务。

### v2.1.0 外部模型授权与技能（隔离 TLS 联验，新执行）

`py -3 -X utf8 -IBu qa/validation/node20/repository-external21.py`，`dist/repo21/external1/{start,result.log,finish}` 退出 0，日志 SHA256 `4ddace8634571728254c38d83f46615ffcdd4ba997441a8624c8e92eb1de7947`。DE-Server a7758f665c1f、节点 5f8cdc1915f9、Worker 5caef17b6bf3 仅替换测试信任根生成 8d3dda964f51，仅供 QA。项目 derc47c11efb628a01 已回收。

Chrome 为首名员工选择 openai/gpt-6.2-sol、工作区授权、2 插件及 2 技能；同一企业同一负责人用 API 创建第二名员工。未授权工作区和复用密钥均拒绝，未占用员工名额。不同容器密封授权，控制文件、环境和管理端公开状态无测试密钥明文。HTTPS 模型替身逐请求核对员工凭据指纹、路由、模型、store=false 和本轮标记，无交叉标记。两条独立 DM，共三轮：alpha 10 次、beta 5 次流式请求；每轮回读两次 skill、编辑和展示工具调用及文件内容。删除仓库测试凭据、重启 alpha 后新文件未出现在 beta。身份与推理由测试服务提供，不等于线上 MaaS、计费、真实模型自主选工具或 IM 文件下载验收。

### v2.1.0 身份识别（取代跳转授权方案）

MaaS 后续承载部分 DE-Server 与 Repository 配置；当前不引入浏览器跳转、授权码、回调或自动续期，不新增 MaaS 接口。使用现有 Repository /api/v1/me 的 organization scope、orgId、userId，对照 DE 当前企业的启用成员 im_wey 映射。只认服务端核实的 ID，不接受浏览器自报身份。用户标识是仓库访问凭据对应的主体，不是 DE 管理员的登录 ID。读取目录和下发前复核；账号切换到同企业未绑定成员也拒绝。旧 OAuth 实验已从两仓工作区搁置，不属于本版本。

`dist/repo21/identity1/result.log` SHA256 ff904ff25778385715c8046ec20279a7f881768e5d529f3bcbde9db8091c1740，隔离 Repository 身份：企业 7 用户 101 通过，同企业未映射用户 104 和跨企业用户均拒绝；Chrome 入职、回退、节点重启回执恢复均通过。未连接生产 MaaS。继续保留通用插件隔离和正式交付包验收。
### v2.1.0 Headless 声明组合包 · 本地联验

`office-kit` 单包同时注册编辑和展示工具。Server 只提取受支持的工具 ID，拒绝包内及包间重复、脚本、任意参数和未准入工具；Worker 独立复核并仅挂载 SDK 内置模块。保留单工具旧字段兼容。选择时展示工具列表，员工详情展示清单、包版本及摘要前缀；清单是已配置内容，不等于逐项实时运行探针。未开放第三方可执行代码。

`dist/repo21/composite/a1/result.log` SHA256 f9c7740ecc32b5bf72534a7b4855e9bcebdf1c512d11f1c4be43598ae74c8625，退出 0。Server 5f109ee6bbc7、Worker 6ed9a18dd703、Node 5f8cdc1915f9。Chrome 选 1 组合包和 2 技能，拒绝重复工具、shell-kit 和 script-kit，未污染已选列表；写入失败回退、回执存储故障、节点重启重放和员工重启后，账本及工作区文件回读通过。模型与身份为隔离服务。40 项管理端、38 项 Worker、Chrome mock 通过，测试资源已回收。后续集中验收需统一制品与运行状态回读；此项不等同于任意 JS 插件沙箱。

### v2.1.0 运行状态核对 · 本地候选

管理员在有仓库清单的动态员工行点击「核对运行状态」。Server 对当前租户、员工、版本和容器发起只读任务；节点须在心跳中声明 repoProbe，读取 Worker /state 并比对版本与有序包摘要。仅接受当前分配、容器和探测任务的签名回执。已加载和运行时已处理对话不同；后者不是每个工具都被使用的证明。结果为本次快照，不是持续监控。升级顺序：先升级识别 repoProbe 的控制端，再升级节点；旧控制端严格拒绝新增心跳字段。

`dist/repo21/probe/a1/result.log` SHA256 09f39f282544d87714dda4261638ce16261b265d5aac16675794e6f4f680e8e0，退出 0。Server e8fad26debe5，Node 04f7c2f924df，Worker 6ed9a18dd703。Chrome 对 e451009b1ed1bb08817f0 实测 loaded → active → 重启后 loaded → active，四次 control.json 均未被探测改写。组合包、写入失败回退、回执故障与节点重启重放同轮通过。drift、过期及外部容器回执由单测覆盖，未用真实错配容器验收。管理端 40 项、Go vet、Linux Node、Chrome mock 通过；首轮 Go 测试心跳字段数旧断言失败，已改为逐项包含 repoProbe 再通过。测试身份与模型为隔离服务，已回收资源并复核测试输入摘要。下一步：冻结同一候选，核对版本标识，打包并从包执行回归。
