# WeyAi-DE｜v2.0 集中验收路线

2026-12-18 · 基线 2.0.0-alpha.1 / 离线演练包 R2。面向开发、测试和现场部署。**未签收，以下版本为计划，不是发布标签。** v2.0 为集中人工验收点；中间版交付可运行的隔离成品和验证记录，不逐版等待批准。原试用栈保持独立。

## 当前摘要

已用不同内部构建分项验证 Cumora 双端会话、DSH 工具、文件转交、MemOS、重连、撤权、同机带写冷回退。R2 仅在已有镜像缓存的同一 Docker Desktop 引擎上验证了独立目录解压、四镜像导入、五服务启动、组织数据恢复。它主动拒绝 SSO（409），客户端指向 `im.qa.invalid`，启动器依赖 Windows Python；不能据此认定客户环境可用。当前没有经确认的企业 IM 域名、独立客户机或正式签发授权。依据：[部署边界](README.md)、[离线演练](OFFLINE.md)、[原客户端审查](../../de-im/enterprise16/Cumora-client-review.md)。

## 唯一 Next Action

A2：用同一企业两个不同部门的真人账号和一个外部企业账号，先复现成员端无法按部门发起真人私聊，再实现从组织树单击同事、双方收到消息、再次打开返回同一会话的最小链路。无需等待正式域名。

## 版本任务与退出条件

|ID|版本 / 前置|责任及改动范围（新建标注 +）|本版可操作结果与必须回读|状态|
|---|---|---|---|---|
|A2|2.0.0-alpha.2 / 基线|组织与 IM：`de-server/tenant/bridge16.py`、`de-im/enterprise16/main.mjs`、`member-api.mjs`、`de-im/client/renderer.mjs`；+ `qa/validation/im-client/people20.py`|部门树→真人私聊→Web、Electron 互发。管理员调岗后树更新；同一对用户并发打开只得一个房间。跨企、停用、非负责人员工私聊拒绝，无房间及消息副作用。|计划|
|A3|2.0.0-alpha.3 / A2|员工与治理：`de-server/tenant/admin16.html`、`provision16.py`、`de-client/enterprise16/worker16.py`、`de-client/runtime16/employee_dsh.py`；+ `qa/validation/im-client/employee20.py`|管理员为单员工换钥、撤销、暂停、恢复、离职；密钥不回显、不复用、不跨地址。显示真实模型失败和用量。两员工各用自己的授权；工作状态区分已回复与实际工具成功，不编造进度。|计划|
|B1|2.0.0-beta.1 / A3|部署：`deploy/enterprise20/` 新建 `install.sh`、`stack.sh`、`backup.sh`、`restore.sh` 和 `compose.yaml`，复用四卷快照；+ `qa/validation/im-client/linux20.sh`|干净 Linux x86_64 仅需 Docker 与 Compose，离线导入、初始化、启停、备份和恢复无需宿主 Python。先验证错误包、密钥丢失、卷非空拒绝，再核对恢复后账号、消息、附件、记忆、计量。|计划|
|B2|2.0.0-beta.2 / B1|客户端与网关：`de-im/client/desktop.mjs`、`auth.cjs`、`loopback.cjs`、`de-server/tenant/member_native.py`、`im_sso17.py`；+ `qa/validation/im-client/origin20.py`|同一安装包按企业受信配置连接 HTTPS/WSS；只接受已授权源，主进程、渲染器、CSP、重定向及回调一致。配置篡改、证书错误、回环占用、重复授权码均不发放会话。隔离双网络先验，真实域名后验。|计划|
|RC1|2.0.0-rc.1 / B2|集成：`qa/validation/im-client/bridge20.py`、`upgrade20.py`、`offline20.py`；+ `qa/validation/im-client/release20.py`|固定单一提交、镜像摘要和安装包，在授权服务器与另一台干净 Windows 机实装。双端真实 MaaS 登录、员工工具与记忆、跨端协作、断网重启、双租户撤权、持续负载、升级新增数据后回退及卸载。|待外部资源|
|GA|2.0.0 / RC1|发布负责人：`deploy/enterprise20/bundle20.py`、`offline.py`；+ `deploy/enterprise20/ACCEPTANCE.md`|按批准的签名与分发流程验证安装包和离线包；核对人工验收记录、恢复步骤、旧栈切回与独立切流批准。未获批准只保留候选。|待签发与人工验收|

## 范围与风险

- 事实源：DE-Server 管企业、部门、人员和员工生命周期，IM 只接收组织投影并控制通信；真人身份由 MaaS 验证，DE-Client 实际执行。不能用客户机自报企业替代服务端校验，不能借用模型密钥。
- 首版附件保留已验证的单份 UTF-8 文本路径和授权副本。图片、PDF、Office 扩展及插件全量清单另列兼容性核对，不视作已支持；如为首发必需则在 RC1 前确认范围。外部群聊默认拒绝，开放须先明确成员数据范围、费用与撤权策略，不能以本地模型代验。余额不足要反馈真实错误，不在 DE 另建计价系统。
- P0 停止条件：出现越权、丢消息、重复任务/计费、密钥泄露、回滚丢数据，停止放量，保留现场；发送超时先按 clientId 查证。回退前停写，按最新四卷和配套凭据恢复到空项目，不覆盖原卷。外部服务地址与权限未确认时仅做隔离试验。
- RC1 需提供已登记的企业 HTTPS Origin、证书、可部署的测试服务器、独立 Windows 客户机、测试成员及按员工授权的模型额度；不把账号密码或密钥发到聊天。真实账号、计费、签名、生产切流分别授权。未签名包不发布，不启用原厂更新源。
- v2.1 独立：知识库先接授权库列表、检索及预览，再做写入、撤权和员工独立访问；MaaS 自动下发、完整计价与组织同步按接口契约另排。移动安装包、高级群治理、审批流和自动更新平台不阻塞当前主线。

## 验证与交接

工作目录为仓库根，基础回归：

```bash
(cd de-server/tenant && py -3 -B -m unittest test_platform16 test_provider16 test_workspace16 test_im_sso17 test_member_native)
py -3 -IB qa/validation/v16/test_qwen16.py
node --check de-im/client/renderer.mjs
```

集成前按 `de-im/upstream.lock.json` 准备 LF 版 Cumora 源和匹配镜像；`qa/validation/im-client/native-member.sh` 必须指向匹配的 IM 镜像，不使用在役卷。B1 后在干净服务器复跑对应部署与回退流程。RC1 用独立测试企业，至少双企业、双负责人、两员工，记录负载并发、持续时间、P95、错误和缺计量数；性能阈值在测试前冻结。一次交付提供版本、启动与停止方法、可操作路径、实际结果、已知限制和回退路径。记录 SHA、镜像、退出码、消息与文件校验摘要，不入库原始会话、凭据或客户数据。已通过的历史记录不自动继承为同版放行证据。
