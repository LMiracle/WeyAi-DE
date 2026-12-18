# Cumora 原始客户端源码审查与 DE-IM 最小改造路径

> 这是什么：从人类登录、发消息到员工回执，核对 Cumora 原版、DE 运行版本和缺口。
>
> 给谁看：产品、IM、MaaS、桌面端及交付团队。
> 状态：2026-12-17 本地评审结论；已做源码、运行镜像、公开入口和上游定向测试核查。**不是新客户端已上线**。未构建原版安装包、未签发，未测生产负载，未改共享服务。

## 0. 决策

**把 Cumora 原版 React 客户端和 Electron 主进程作为 DE-IM-Client 的产品基线；继续使用现在的 DE-IM 数据、组织同步、WeyToken 身份桥及 DE-Client。先验证一条只读会话，再切写入，最后换入口。** 不再给手写 HTML 和 WinForms 增加长期功能，也不复制一套新的 IM 数据库。现版保持为可用的回退入口。

原版也用 Web 技术，不是 C++/WPF 原生控件。差异是原版带完整消息状态、重连、桌面集成与本地资源，现版是访问本机站点的薄窗体。若产品硬约束是完全禁止网页渲染，Electron 同样不合格；那是另一次选型，而不是 Cumora 二开。

**最大的成本在服务端契约而非颜色或框架。** 现版只给成员四个业务动作，且按负责人约束私聊。不能把上游 `/api` 全部接到公网，也不能认为替换 HTML 就能用。短期保留现版的最佳理由是现有受限访问和转交、归档已经跑通；若新链路不能证明成员撤权和历史权限，停在灰度，不切流。

## 1. 来源与版本

|对象|现场结论|
|---|---|
|官方仓库|[yetone/cumora](https://github.com/yetone/cumora)，[MIT](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/LICENSE#L1-L21)，分发保留版权和许可，品牌、图标、字体、依赖分别检查。|
|项目基线|[锁文件](../../de-im/upstream.lock.json) v0.18.10，`c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b`；本次官方 Git tag 解引用与项目一致；树 `7ffc5160acacd2a3156fc7e62e8955925fb72fab`。锁文件记录标签未签名，哈希一致不等同作者签名。|
|上游 main 快照|`9f9386ab0befdc0aa4b4ffd00b7153c7eb8ca5fe`，package 0.18.11。两提交仅 7 个文件变化：版本/锁、Codex provider、RPC 和相应测试；`src` 与 `electron` 各自树哈希完全一致。暂不为客户端升整套后台。|
|本地 DE|`f39cdc5fe227dcf3d8e30a211b7e3bf981961516` 加工作区改动，含未提交桌面授权、附件与 Worker 修复。不是只看 HEAD。IM 镜像 `ad39743c0d9a7227f7e2cb79a282c21283d1b6147fcc06347ea84ae8e04d8a0b`；现场 `/app/main.mjs` 与工作区 SHA-256 同为 `44984c46ecab4f95636ed772e258bb0e706e1e5090843ab62c17817b43d03267`。|
|补丁与构建|锁中 patches 为空不代表成品无改动。[Dockerfile](../../de-im/enterprise16/Dockerfile) 继承实验基础镜像，[build.mjs:4](../../de-im/enterprise16/build.mjs#L4) 按序应用 11 个员工补丁及启动脚本变更，再带 SQL 和新入口。运行容器 `ws.ts/auth.ts/realtime-outbox.ts` 与上游 SHA-256 前 12 位分别同为 `d1cf1b36a69b/8d0250b97c62/4706ade6cac1`，`api/router.ts` 不同（DE `529b3a8c6157`、原版 `3061385d5af8`）。镜像没有 `/app/src/App.tsx`。|

本地旧 `.t02-cache` 是部分克隆，压缩包不完整。本轮另从官方拉取，在 `dist/review-cumora-v01810` 建立 detached 工作树，未改原版。`package-lock.json` SHA-256 `fab1d7443a7b97869415b280b7c53296a52d9efeed7f7a20ea27fb8fcdef2c72` 与项目锁一致。此目录是检查用缓存，不要成为构建依赖。建议构建按 SHA 获取源、验证锁、应用独立客户端补丁并校验上下文；不要直接复制缓存入库。

## 2. 谁负责什么

|组件|身份和事实|不能越界|
|---|---|---|
|MaaS|真人企业授权 → `org_id/user_id`；员工模型授权是另一条链|不得把员工模型密钥给真人客户端，不按姓名推断成员|
|DE-Server|超级管理员；组织、部门、成员绑定、员工、负责人、模型和生命周期|不进入每条消息的转发或模型执行路径|
|DE-IM / 身份桥|核验成员映射、会话、可见范围、消息、附件、未读和事件|不接受前端自报租户，不反写组织主数据|
|DE-IM-Client|人类 Web / Electron，共用视图、状态和协议|不发放权限，不接入员工 Runtime 秘钥|
|DE-Client|一员工一工作机，独立 DSH、工具、记忆和模型授权|不由 Cumora 自带 Agent、配对向导或托管模型替代|

管理路径：管理员 → DE-Server 建档、绑定和分配 → 同步到 IM 的 users / company_members / participants / de16_people → 配对员工与 direct / group → Worker 激活。停用、解绑、调岗和离职必须更新投影及实时授权。

日常路径：真人 → WeyToken SSO → 企业成员会话 → IM 写消息和事件 → DE-Client 通过 `/runtime/*` 获取被允许的上下文 → DSH 处理 → IM 引用回复 → 人端实时收取、断线后补读。DE-Server 不应为每条消息在线背书。[Worker 请求](../../de-client/enterprise16/worker16.py#L147)、[原版独立 Runtime 路由](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/agents/runtime/server.ts#L1-L17)。

## 3. 原客户端与打包

|层|原版实现|DE 复用与必要改动|
|---|---|---|
|渲染|[package.json](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/package.json#L24-L136) 声明 Node ≥20、React 18.3、TS 5.6、Vite 5.4、Zustand 5、Tailwind 3、Tiptap 等；版本为声明范围，不是实测安装版本。|保留单套 React；原型只约束视觉与工作流，不接入模拟数据。|
|入口|[App.tsx](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/App.tsx#L47-L125) 与 [桌面结构](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/desktop/DesktopApp.tsx#L1-L23)；[宽窄分流](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/App.tsx#L182-L190)。|保留 Rail、ConversationsPane、ChatPane、InfoPane、ThreadDrawer、TitleBar，窄屏也要裁剪 MobileApp；仓库另含 Capacitor、Android、iOS，不纳入本轮。|
|冷启动|[AuthGate](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/components/AuthGate.tsx#L47-L83) 恢复会话后请求 auth/me；App 同时启动消息、成员、会话、Whispers、Computers、偏好设置。免费层且已加载但无自有电脑时可能进配对引导。|在初始化、视图路由、快捷键、通知落点与菜单同用 DE 能力配置；停用不需要的初始化，避免隐藏按钮后仍触发请求或向导。|
|桌面|[主进程](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/main.cjs#L1207-L1211) BrowserWindow + contextIsolation、禁用 Node 集成；[装载](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/main.cjs#L1314-L1338) 开发加载 Vite，生产 `app://cumora/index.html` 读本地 dist；[preload](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/preload.cjs#L5-L61) 受控 IPC。|保留窗口、单实例、[托盘](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/main.cjs#L1000-L1009)、原通知与未读、点击回到会话。外链与授权单独做来源校验，不照搬放行任意 HTTP(S) 的处理。|
|现版|[Client.cs](../../de-im/desktop17/Client.cs#L9-L10) WinForms/WebView2；[Policy.cs](../../de-im/desktop17/Policy.cs#L4-L6) 指向 `127.0.0.1:18672/?desktop=1`。|仅保留回退，不把现版 WebView2 和 Electron 做两条长期产品线。|

**打包链。** `npm ci` 后 Web `npm run build`（`tsc -b && vite build`）；联调 `electron:dev` 会先跑 migrate 并启动 Web + API，不能直接对现有数据运行。开发代理 [vite.config.ts:45](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/vite.config.ts#L45-L49) 转发 `/api`、`/uploads`、`/ws`，不是生产网关。Windows `npm run electron:build:win` → electron-builder，Electron ^33.4.11、builder ^25.1.8，[ASAR、files、protocols 和 publish](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/package.json#L137-L174)，[产物](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/package.json#L175-L225)：Windows x64 NSIS、macOS x64/arm64 DMG 和 ZIP、Linux x64 AppImage/deb。安装包带渲染资源，不含 IM 服务、数据库或 DSH。原版 release.yml [移交另一仓库](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/.github/workflows/release.yml#L1-L8) 签发发布；不是拿到源码即可复用签名。[自动更新](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/autoUpdater.cjs#L168-L179) 默认检查上游。

首包使用独立 appId、产品名、图标、协议、用户目录、签名和输出目录；禁用原更新 feed 和发布任务，先 `npm run build` 再本地 builder `--win --x64 --publish never`。检查 Electron 支持周期、依赖、遥测、崩溃上报和外连后再发版。先用本地资源启动且断网仍能看到登录页，再测系统浏览器回调、通知、托盘、中文路径安装升级和卸载。不要将管理员后台本机端口当生产用户电脑的服务地址。

## 4. 协议及不兼容点

|步骤|Cumora 源码事实|当前 DE 与最小接缝|
|---|---|---|
|身份|[原桌面](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/main.cjs#L378-L412) 有系统浏览器、本地交接、nonce 与 `cumora://` 后备；[会话 store](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/stores/auth.ts#L31-L72) 持久化原 token。|与现有 WeyToken PKCE 不是同一协议。保留 [im_sso17](../../de-server/tenant/im_sso17.py#L42-L92) 的 start、回调、poll、logout、org+user 映射；不用原版第三方登录或把原 token 放 URL。令牌优先内存，需持久化另走安全存储。|
|桌面回调|原版 [loopback](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/main.cjs#L103-L123) 与 [nonce](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/electron/main.cjs#L451-L518) 可借结构。|现在 `weyai-im-desktop` 的 `127.0.0.1:18672/sso/desktop` 由**本机 Python**接收，Web 为 `/sso/callback`。Electron 生产 Origin 并非现行 Python 允许的 HTTP Origin；[网关](../../de-server/tenant/member16.py#L32-L45) 还不支持完整跨域预检。首轮由主进程通过窄 IPC 发起和轮询，利用现有本地回调；异机时由桌面主进程仅监听本机回调并将 code/state 经受控 TLS 交给远端 broker 校验，nonce 只由发起方持有。不能同时让两个程序占同一端口；若换回调须同步 MaaS 白名单。|
|HTTP|[client.ts](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/api/client.ts#L32-L45) 按运行覆盖、构建地址或同源请求 `/api`；[Bearer 和 x-company-id](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/api/client.ts#L104-L112)。[requireCompany](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L281-L304) 指定非成员企业拒绝，没传则回退最早加入的企业。|DE 必须从有效绑定推导租户，不使用默认回退。禁用任意 serverUrl 覆盖。只开放已审核的方法和路径。现网关仅 me/history/send/download，不是兼容 API。|
|真人会话|[DE main](../../de-im/enterprise16/main.mjs#L47-L76) 仅回环挂载原 API，human() 每次创建临时会话并 finally 删除。|保留 DE 会话为唯一对外身份。新增同源、白名单的 Cumora 兼容入口，复用原 router，按映射在服务内生成受限上下文。首个切片可复用临时 session；若改成长会话，必须与租户、绑定版本、登出、停用一同失效。严禁全量反代。|
|消息|[分页、线程及写入](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/api/client.ts#L1140-L1173) 传 body、attachments、quotedMessageId、clientId，回 id/sequence；[服务端去重与 outbox](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L4420-L4459)；[本地乐观合并](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/stores/messages.ts#L310-L343)。|DE [自行生成随机 clientId](../../de-im/enterprise16/main.mjs#L180-L207)，只返回 id，拉最近 100 条。需保留上游原始 DTO 和同一次发送稳定 clientId，避免超时重发执行两次；不能从简化历史反推 sequence。|
|实时|[客户端](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/api/client.ts#L1659-L1705) POST `/api/auth/ws-ticket` 再 `/ws?t=…`，JSON 事件，500ms 至 8s 退避；[票据](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/auth.ts#L139-L166) 60 秒、一次性；[服务端](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/ws.ts#L1189-L1249) 消费票据后取用户成员关系，[Redis 订阅](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/ws.ts#L1342-L1349)。|[DE 启动](../../de-im/enterprise16/main.mjs#L221-L263) 已有 outbox，但没有挂 `attachWebSocket`；[页面](../../de-im/enterprise16/index.html#L412-L422) 是 3.5 秒轮询。复用原 WS，不另写事件总线；在专用 IM HTTP server 挂一次，边缘代理转发 Upgrade，签票和连接绑定用户、企业、会话、revision，撤权踢线，阻断旧票，不能只校验握手。|
|恢复与隔离|[会话重取](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/stores/conversations.ts#L297-L310) 和 [消息补读](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/stores/messages.ts#L859-L877)，不是 Redis 离线缓存。用户级连接可承载多个已授权企业；[过滤函数](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/lib/tenant-events.ts#L23-L27) 兼容未带租户帧。|沿用 store 补读和上下文隔离。服务器按当前绑定、会话成员、员工可见范围过滤，未标租户的业务事件不能作为授权依据。跨企业合法多成员事件不等于泄漏。|
|附件|[原策略](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/shared/attachments.ts#L9-L13) 最多 16 件、单件及合计 25 MiB；[能力发现、本地或预签上传](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/api/client.ts#L1258-L1329)。|现版单文件 Base64 上限 2796204 字符，另有请求体约束。[下载和转交](../../de-im/enterprise16/main.mjs#L184-L215) 强依赖会话、消息、索引、文件校验。首版按小限额，下载受控；不直接开放原 `/uploads` 静态目录。|

## 5. 功能取舍与风险

|用户操作|原版可复用的实现|DE 决策|
|---|---|---|
|打开会话，置顶、免打扰、已读、输入状态|[会话接口](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L3802-L3858)、[输入与已读](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L3976-L4025)，列表、未读和通知组件|保留；验证主动阅读、双端未读和重连，不把显示红点当作已读同步。|
|输入、草稿、@、引用、线程、表情回应|[ChatPane](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/desktop/ChatPane.tsx#L657-L689)、[线程 API](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L5040-L5053)、[反应](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L5139-L5154)|保留；@ 要以实际 participant ID 触发已有数字员工路由，验证普通文本同名不误唤醒。|
|通讯录、按部门查人、真人私聊|[participants](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L2537-L2551)、[direct](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L3730-L3750) 支持同公司 agent/human。|复用列表和私聊。部门树来自 DE-Server 同步，不在 IM 管理组织。现版 [me](../../de-im/enterprise16/main.mjs#L155-L166) 只给负责人名下员工，不能当全员通讯录。普通人能否与非本人负责的员工私聊仍受 DE 限制。|
|建群、改标题/主题、邀请、退出|[GroupCreator](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/components/GroupCreator.tsx#L26-L90)、[建群](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L3617-L3639)、[成员与退出](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L3893-L3960)|先保留受管企业群。现版 [roster](../../de-im/enterprise16/main.mjs#L78-L110) 同步会重算群成员，不能直接开放退出；自建群需独立于受管群，不默认继承员工席位、权限或唤醒。|
|搜索消息、下载、转交|[搜索](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/server/src/api/router.ts#L5356-L5388) 与附件 UI 可复用|搜索须先验证权限范围。普通消息转发不等于员工交付物授权转交。保留 DE 副本授权、只读归档、离职与撤权。|
|撤回、编辑、通用转发、群主转让、群管理员与公告|当前固定版未确认完整客户端→路由→权限闭环；topic 不是强制公告|不作为已经具备的能力对外承诺，默认隐藏。需单独评估，尤其不能假设撤回已触发的模型任务会被取消。|
|数字员工工作、协作及状态|现有 DE 员工身份、会话、引用、附件交付、DSH|使用原消息呈现和成员卡片，状态来自真实运行事件。不要加入接单/审批引擎。[当前外部模型 DSH 群聊保护](../../de-client/runtime16/employee_dsh.py#L62) 仍拒绝该路径，不能因接了群 UI 就认定远端员工能群聊。|
|知识库|原版 Documents 有文档协同；不是 WeyAi 3 企业知识库|保留“知识库”独立入口，复用 WeyAi 3 的权限与交互设计；未授权空态。阅读/上传/写权限按企业和库分别校验，不拿 IM 附件或员工模型 Key 当授权。|
|原产品其他能力|[Rail](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/desktop/Rail.tsx#L9-L33)、DesktopApp 有看板、日历、文档、Whispers、Agents、Convene、观测等入口|首版仅消息、通讯录、知识库、必要设置和账号。隐藏管理、电脑配对、模型配置、邮件、发布等非主线能力；后端同时禁用无关操作。|

**阻断切换的三个问题**

1. **权限扩大**：同租户 ≠ 可以访问其所有员工。原 `direct` 的参与者规则不能替代 DE owner/direct 准入。对列表、按 ID 读取、引用、附件、搜索、WS、通知预览使用同一条授权判断。单纯屏蔽按钮不合格。
2. **桌面异机登录**：现有回调指向使用者本机，不能要求每个客户电脑跑 Docker。先验证单机，再以独立客户机验 `app://`、回环、端口冲突、超时重登、网关域名和证书。系统浏览器仅打开完整且符合允许规则的授权 URL，不能删 PKCE 参数，也不泛化为任意外链。
3. **切换期间重复写入**：不双写。A/B 只比较只读快照；发送端一次仅启一个实现。对断线重试核对持久化 ID、引用 ID、Worker 执行次数及计量；撤权期间不得收到迟到消息或下载。

## 6. 最小实施顺序与停止条件

|阶段|最小改动|放行证据|
|---|---|---|
|M0 原版基线|固定 Git SHA + lock 的独立构建目录。Web 与 Windows NSIS 用同一份渲染资源。先验证首包，再做品牌、导航和功能开关。|干净环境能重建；安装后无上游业务/更新外连，断网显示本地登录，旧版仍可用。|
|M1 只读联通（第一优先）|沿用 SSO broker，在 IM 内增加受限真人入口。只打通 auth/me、participants、conversations、指定会话 messages、ws-ticket 和 `/ws`。优先复用 Node 的 HTTP/Upgrade 支持；Python 继续处理 SSO，不用 BaseHTTPRequestHandler 自写 WS 协议。|A、B 两企业和两位负责人登录，历史消息 ID、顺序、作者、未读与原库可比；跨企业、同企业非负责人、过期票据、停用、解绑全部拒绝，含已打开连接。未通过则停在此处。|
|M2 写入与恢复|放行发送、引用、已读、受控附件、搜索及必要通知；保留归档/转交扩展。只切一名测试成员。|Web 发随机标识，员工仅一次执行并引用回复；Windows 看同一消息 ID，断线补读、重复点击和丢 ACK 不重复；附件按字节比对，撤权后旧链接不可用。|
|M3 裁剪上线|按原型调整主题、布局及知识库入口。先常规真人群，再逐项开放员工入群；保留管理员治理。|两台机器、托盘通知点击、所有入口权限、升级卸载与回滚均验收；保留旧入口直到新端通过。|

推荐迭代方式：在 `de-im` 维护 upstream 锁、分开的 renderer/electron/server 补丁及 `DE` 扩展；网关通过同一外部源分流 SSO、受限 `/api` 与 `/ws`。若出现大面积 DTO 重写，回到原 router 的策略层做最小差异，不新写消息协议。若不能在原 WS 绑定 DE 当前身份或安全撤权，保留旧网关和轮询作为临时回退，不能裸露原端口。**本报告不建议替换 DSH、迁移消息库、触发 MaaS 发布或立刻删除 C# 旧版。**

## 7. 验证记录

- 对 `18672` 的无凭据 GET：`/`、`/?desktop=1` 各 200；`/api/auth/me`、`/api/conversations`、`/ws` 各 404。另用标准 WebSocket Upgrade 请求 `/ws` 仍为 404。结合启动挂载，只能判定当前成员入口未提供上游协议，不是原版缺 WS。
- 执行原始 `isForActiveWorkspace`，当前企业 a，对 a、b、缺失标签的结果分别是 true、false、true。调用层见 [participants store](https://github.com/yetone/cumora/blob/c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b/src/stores/participants.ts#L177-L205)。这证明客户端兼容逻辑，不是越权实证。
- 初次裸 Node TS 执行遇到两个无扩展名 import 无法解析，改用原工程的 tsx 方式。隔离 Docker、禁网、只读源码，Node 24.14.1；14 个测试文件，73 项中 72 通过、0 失败、1 跳过。跳过的是 Windows Unicode 路径命令测试，随后 Windows Node 26.14.0 执行 `electron-cli-path.test.ts` 3/3 通过，包含该项，重复测试不叠加。部分 Electron 测试只做源码断言，**不等于安装包实测**。未运行全部测试、生产签名、实际原版双端登录或 RTC 性能验证。
- 复核命令（固定源码根目录，已安装锁定依赖时；本机实际用 IM 镜像的 tsx loader，无需安装依赖）：

```sh
git rev-parse HEAD HEAD^{tree}
git diff --stat v0.18.10 9f9386ab0befdc0aa4b4ffd00b7153c7eb8ca5fe -- src electron shared server/src/api server/src/ws.ts
node --import tsx --test server/src/__tests__/electron-auth-handoff.test.ts server/src/__tests__/electron-cli-path.test.ts server/src/__tests__/electron-native-image.test.ts server/src/__tests__/electron-renderer-url.test.ts server/src/__tests__/electron-tray-unread-dot.test.ts server/src/__tests__/electron-window-size.test.ts server/src/__tests__/ws-tenant-events.test.ts tests/attachment-policy.test.ts tests/composer-attachments.test.ts tests/composer-drafts.test.ts tests/composer-overlays-scope.test.ts tests/conversation-row.test.ts tests/create-idempotency.test.ts tests/message-attachments.test.ts
```