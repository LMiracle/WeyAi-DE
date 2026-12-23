### RC.7 隔离 PC 首轮联验

锁定 Cumora c9dab4ae53ef，core.autocrlf=false 导出，复用同 lock 的依赖。仅允许 2.0.0-rc.7 使用 profile.invalid 签名配置构建，不放宽线上版本。dist/rc7/pc/release/win-unpacked/WeyAi IM.exe b23837b7bf62，resources/app.asar 8f1c943b2a37。临时 QA 签名私钥在 dist/rc7/key（Git 忽略，禁止随包分发）。真实 Windows Electron 解包运行，非安装测试。

`py -3 -IBu qa/validation/node20/rc7_stack.py`，dist/rc7/live1/result.log SHA256 7d1ec9fcc5877123cfc63d725363f9dc040acb440161e7340026cc86daae0751。复用固定 RC.6 ZIP 的 Server、IM、Member、候选 Worker，固定席位隔离 Compose。真实管理员入职、签名配置导入、PKCE 回调、WSS、通讯录、DM 和群聊发送及引用回复、文件选择/上传/预览、独立成员 API 字节比对、退出及 Worker 重启后原会话回复通过。群由 API 创建。模拟外部身份交换与模型，不代表线上 SSO、真实模型或安装器；未动现网。临时项目及卷回收检查通过。

### RC.7 Windows NSIS 载荷及冷重启

`dist/rc7/pc/release/WeyAi-IM-Setup-2.0.0-rc.7.exe` SHA256 1804123e1ae3f6c6e55400fec4d9fe24f8ef11b6b439842f0d99b2fce81edd8c。未签名，使用预构建载荷。7za 对嵌入归档提示尾部数据，解包成功，73 个文件路径和 SHA256 与 win-unpacked 全量相同。宿主有正在使用的正式客户端，未运行安装向导、未覆盖用户目录；安装/卸载留待独立 Windows 环境。

DE_RC7_RESTART=1 运行 rc7_stack.py。首次退出后渲染器未回报 close，改由网关核对双端套接字归零。第二轮冷启成功但测试总超时 130s；仅调整双进程测试总时限，第三轮退出 0。dist/rc7/restart3/result.log 49bc47d3cba72f45555c1244b77a6e670f34b9f0cb917cb21393908401b9dd54。安装包解出程序 54280 → 36604，同临时目录保留签名企业配置，登录令牌仅内存，重启后先登录，重新 PKCE 后历史群聊和原附件预览可用。私聊原会话新消息 m-24f1ace2-23de-479a-8b38-542e06935d1a 由独立 API 回读唯一引用。登出及 Worker 重启通过。固定席位，本地身份/模型夹具，非正式安装验收。

### RC.7 动态节点与安装包载荷联验

`py -3 -IBu qa/validation/node20/rc7_dynamic.py` 退出 0，dist/rc7/dynamic1/result.log SHA256 083cd20183a2ba7938022e6a3f5b4a7b7018aedb3ea7d27d92b9e0d01c6c6e85。驱动 fc6c11422c7c、桌面验证 344dd6b488d5。RC.6 ZIP 固定 Server/IM/Member/候选 Worker，从包解出 Node/Edge，关闭固定席位。RC.7 NSIS 解出 EXE b23837b7bf62 和 asar 8f1c943b2a37。隔离项目 derc47054b2d2d1a15 节点 da82e130a0566a812cbd0b548c372bfa，员工容器 b2bc249e95da，无 Docker socket。签名心跳、管理员 API 入职、PC 进程 9108→42984 配置保留重新登录，群聊回复、附件预览和独立字节回读。撤权后 resume 403，重授权仍暂停，显式恢复后原私聊 m-e2b55c64-5a2c-4305-ab8d-14da1b74945e 唯一引用；首次、重启后、重授权后三条私聊均独立回读。离职后 exited/no，重新登录读取原会话 readonly/retired，成员写入 403。登出、网关连接与本轮容器/卷/网络回收通过。模拟外部身份及模型，不含真实安装和异机。

### RC.7 双成员、双动态员工联验

`DE_RC7_TEAM=1 py -3 -X utf8 -IBu qa/validation/node20/rc7_dynamic.py` 退出 0。team1 在 PC 私聊超时，夹具给同一 Alpha 账号生成两套标记；改为 API 与 PC 共用标记，Beta 独立，保留跨账号污染拒绝。team2 证据 `dist/rc7/team2/result.log` SHA256 d36ff22d2dbf61c9f2989c97a325847ef6f0965fd55c0b1cf933a37240bfb1f0。驱动 a35ccd1aa2b7、Beta 网关覆盖 07b45237ad30、桌面 08455034ddab。沿用 RC.7 NSIS 解包及 RC.6 固定镜像，两名员工独立容器与卷。

两位成员各自登录网关，A/B/A 私聊标记和回复隔离，互读写对方会话 404。指定成员→仅群→无权限→重新授权，旧私聊读写拒绝、仅群可点名、重新授权原房间与历史恢复。PC 发送任务 m-5fd23f5a-4be8-4621-9f06-226f40b044b7，首位员工公开喊小刘，第二人依据公开回复核对 37 件，双网关同序回读两条原文引用，未出现嵌套循环。附件、重启、撤权再授权、离职只读复验通过，另一容器仍运行。单 PC + 第二成员 API；模拟身份和模型，不证明真实模型自主选人或长期记忆隔离。项目容器、卷、网络回收已检查。

### RC.7 真实 PC 附件交付与成员隔离

`DE_RC7_FILES=1 DE_RC7_TEAM=1 py -3 -X utf8 -IBu qa/validation/node20/rc7_dynamic.py` 退出 0。首次 files-red 仅上传、旧模型夹具未请求工具，未交付；新增隔离 SSE 工具协议后 files1、files-team1 通过。最终日志 dist/rc7/files-team1/result.log SHA256 b3c4ccf220f80930cec75ced80d728bf0dd04a53eca4ab5712739e48ebc0e443。驱动 e07edc96ab99、模型夹具 9f42efbde270、PC 驱动 1989e2ca7dd5。未改产品或调用外部模型。

RC.7 NSIS 解出程序选择 order.txt，原消息 m-5ab913bd-001d-454f-a92c-2dba7e5c13e3，随机订单号只放附件。夹具根据实际 read 工具结果发出 write 调用，DSH 执行；员工 SQLite 按原消息记录 read、write 各一次，3 次模型请求均有回执。员工接收摘要 808aa5cf96a0，结果摘要 41046a4eef05，引用附件 m-6c42da3c-a066-4041-b495-a419fbefbeb7，工作区、成员端独立回读、Electron 实际下载内容均匹配。Beta 同样可私聊，读 Alpha 两份文件均 404。同轮双员工群聊接力、冷重启、撤权、恢复、归档通过。已检查项目与节点资源回收。模型选工具是脚本化测试，不代表真实模型规划能力、正式计费或任意文件处理。

### RC.7 MemOS 重启及私人记忆隔离

`DE_RC7_MEMORY=1 DE_RC7_TEAM=1 DE_RC7_FILES=1 py -3 -X utf8 -IBu qa/validation/node20/rc7_dynamic.py` 退出 0。dist/rc7/memory1/result.log SHA256 6aff7dc329f7a579666a6a8bb33f196895f8eaab38eebf54ac6dbcc41154abac。驱动 c07fcdb85104，夹具 ed3acdb4db00；memory-red 旧夹具不识别记忆请求，未到召回阶段。

成员网关发送随机代号 m-ef8cec46-d224-4e24-83db-f1c961acfe25，按原消息作业时间戳回读 traces，vec_summary 长度 4096，已处理队列问答清空。仅在临时测试卷停机后移开原 DSH 会话目录，保留 IM 房间和 MemOS，原容器 6d86717bc651 启动时间变化且原记录不变。相同无代号提问：所有者 m-febbee0f-4653-41bb-b7e6-b4e7af431d79 的模型输入仅记忆块有代号，返回匹配；获准私聊的 Beta m-943aca47-ac9e-4d1e-867a-58fab8a6a4bf 的输入与会话均无代号。测试使用真实 MemOS 和脚本化模型/向量，不代表真实语义召回精度或新 IM 房间。后续同轮 PC 工具及交付物、双成员群聊协作、重启、撤权再授权及离职通过。检查本轮容器、卷、网络已回收。

### RC.7 员工换钥与知识库、记忆请求跨迁移联验

`DE_RC7_ROTATE=1 py -3 -X utf8 -IBu qa/validation/node20/verify_rc6.py dist/WeyAi-DE-2.0.0-rc.6-qa.zip 1d3befcb61164a69947a49de1c01bce3f28bc6ce24bc673542ae3c5249f69e17` 退出 0。dist/rc7/rotation2/result.log SHA256 652e09e3dba15c485adf4e542971a0083e0c4a94467320a883282bf63108f1b5；同一测试证书层 Worker c1a08e77665f。rotation1 主动重启后错误复用旧启动时间，修正为确认时间已变再记录基线。rotation_receipt7.py 对不完整记录拒绝，最终两组 10 个不同消息 ID。

动态员工撤权暂停、相同换钥请求幂等、签名确认前重授权拒绝、确认后版本 1 仍暂停、旧密钥重用拒绝。隔离 HTTPS 对端按切换前后分别只接受一把合成密钥；原实例、冷重启、正常迁移 4307f8941393→77894cdf7602、故障回退 37095206f329 均检查实际对话、KB 身份/检索、非流式辅助及向量请求，未见错误凭据。每组五条消息唯一引用，含停源积压；撤销 KB 后无额外检索。管理 Chrome、成员 IM API，非 PC 同轮、非真实供应商注销或计费，非异机。容器/卷/网络及临时标签清理核验通过。

### RC.7 备份 → 升级 → 同版恢复及授权漂移阻断

`--rc7-ops` Chrome 真实操作，固定 RC.6 对应镜像 ID（本轮直接使用本机已加载镜像），Node 95cedb76b2fb。dist/rc7/ops1/result.log 6c45ae317467。先备份并只读校验，86ebf079b54b → 90377c341b54，账本和 MemOS 一致，旧镜像快照恢复预检 VERSION_CONFLICT。新版历史快照 81b83d7c95c5088cfd2ceabf6e783256 后写入新文件与新对话，保护点 c6104a46d1071ae0aa2e68e29068874b。历史隔离卷不带新文件，原卷保留增量。比对 LEDGER_DRIFT 后三卷合并保留当前 control、请求账本、收件箱和记忆任务，历史工作区与 traces 恢复，旧容器 exited/no，候选先 paused、显式恢复；原回复不重放、积压只回复一次，同伴实例不变。非跨版本直接恢复。

`--rc7-auth-restore` 独立合成外部授权场景，临时 TLS 层 9ecfcb74c5b4。ops-auth1 误用冷备前时间，ops-auth2 缺 auditId，修正测试后 ops-auth3/result.log e80c019656ca 退出 0。换钥和 KB 撤权后旧快照可隔离验卷但 AUTH_DRIFT，拒绝合并/切换，历史容器 created/no，当前 keyRevision=1、kbRevision=2、空库，原实例用新钥回复 m-9cbb3bd9-daf7-42ec-bc37-e959ac527f28，未新增 KB 检索。Linux TestRestoreFields53 通过，驱动 53926870ba82。两组均隔离环境，测试资源回收，非真实计费或线上部署。

### RC.7 双动态员工短时稳定性和处理中断

`DE_RC7_TEAM=1 DE_RC7_CRASH=1 DE_RC7_STABILITY=300 py -3 -X utf8 -IBu qa/validation/node20/rc7_dynamic.py` 退出 0。驱动 ebfe6a914a84、stability7.py 4ce5fe87eee9。首轮 stable1 121 秒固定负载 38 条全部正常。含故障轮 dist/rc7/stable2/result.log f293a8fe5ae0，原始逐条记录 dist/rc7/derc477fecd2d41c52.jsonl 89422c7322b6。独立计数 58 个原消息 ID 对应 58 个唯一回复 ID，其中正常 57、明确中断提示 1；两员工 direct_inbox 均按原 ID 单次。管理服务停止期间两条正常；Runtime Edge 停止时两条积压，含断开窗口约 8.14/8.75 秒，非 IM 数据库故障。Node 重启 seq 13→15，容器和卷保持；单员工重启及处理中进程异常退出，Docker 重启计数 0→1，模型端同任务仅一次，未盲重试。另一员工收到正常回复，不以恢复后统一采集时间证明无延迟。

全程 381.797 秒，稳态 301 秒 24 轮，轮询观测 P95 2985 ms。54 条资源样本，稳态两容器 cgroup 内存采样峰值 227.48/177.69 MiB，单核区间 CPU 峰值 50.09%/10.89%，数据文件逻辑增量 272036/228863 字节。模拟模型和身份、真实成员 API，非 PC、非生产容量或长期无泄漏结论。已回收 QA 栈。独立 IM 重启与长期运行仍未验证。

### RC.7 DE-IM 真实重启与双员工 10 分钟负载

`DE_RC7_TEAM=1 DE_RC7_IM_RESTART=1 py -3 -X utf8 -IBu qa/validation/node20/rc7_dynamic.py` 退出 0。dist/rc7/im-restart2/result.log f46b17f91396，驱动 021616c0093d、桌面 6c4cbde44759。停启 IM 前临时冻结测试员工进程制造已入库未消费消息，未改业务授权。仅 IM 启动时间变化。桌面 PID 31308，WSS hello 实例 c41fe914→500294c3，未重新登录；双端回读原房间、群成员、附件及历史引用。待消费 m-6eb8cf33-4a28-487a-a41c-089fe431c0e1 与重连后新消息 m-a323f732-8c95-48e0-b4ca-2db98d30755d 各获唯一引用，私聊游标 8→12。首轮 im-restart1 使用管理暂停，普通 resume 调 direct.skip，暂停期消息虽在 IM 但跳过，需单独明确产品提示/处置，不能将此报成通过或擅自重放撤权期间任务。

独立 stable3 退出 0，dist/rc7/derc474dfc08fb4c04.jsonl 573baf8608e8。全程 685.578 秒，稳态 604 秒 28 轮，66 唯一原消息与 66 唯一回复，65 正常、1 故障中断反馈，未重复执行。轮询 P95 3062 ms，Edge 断线两条均 8500 ms。62 条资源样本，稳态内存峰值 221.97/168.03 MiB。模拟身份和模型，非生产容量或小时级长稳。项目资源已回收。

### RC.7 手动暂停/撤权防重放

原 Worker 普通 resume 只跳过主私聊和默认群，未推进 joinedCursors。dist/rc7/pause-red/result.log 可复现自建群旧指令 m-ee00aec5-f3a1-4392-8b0f-ac65d925bd9f 在恢复后回复。修正为按 IM 当前房间尾部对齐，拒绝游标倒退；维护 restore 不改。管理卡片提示普通恢复不补执行，需核对后重发。Server ccbced9b501f，Worker bd96060a1baf，尚未写入旧 ZIP 或上线。

DE_RC7_TEAM=1 DE_RC7_PAUSE=1，dist/rc7/pause-green/result.log 3637b02b3017；主私聊、第二成员私聊、自建群在手动暂停及撤权两种场景无旧回复和执行认领，恢复后均能处理新请求。Chrome 模拟管理端提示及交互通过。Windows 单测有 4 个缺程序错误和 1 个跳过，改在候选 Linux 容器运行 test_worker16 全部 38 项通过（pause-unit/result.log）。回收检查通过。未验证新候选完整维护流程和成员端提示。

### RC.7 维护恢复回归及统一升级 QA 包

新候选 `--rc7-maintenance` dist/rc7/maint1/result.log a060b5351fa2，Chrome 备份、升级、隔离历史、账本差异拒绝、合并和切换后恢复：私聊 m-9c7ce74e-7403-4351-a2e7-c8a7c224ed5b 与自建群 m-49d51b4f-7ccf-4f73-90b2-57bba927f0b9 各接续一次。历史消息无重复、原会话记忆仍可用。

`dist/WeyAi-DE-2.0.0-rc.7-qa.zip` 1167594094 字节，25 项，SHA256 8d4b3f48609f1262e44335b2ee7ed80a2434c758ae21a26fce72300a9b4c18c6。Server ccbced9b501f，Node 95cedb76b2fb，初始 RC.5.4 用于升级，新候选 bd96060a1baf，RC.7 NSIS 1804123e1ae3。非正式签发。

- dist/rc7/bundle1/mixed/result.log 31e9934fe743：最终 ZIP 内 stack.sh 混合模式启动，篡改拒绝、签名心跳、批量升级、快照、三次 IM 引用、授权及撤权重启、KB 授权/撤权、换钥、离职不自启，退出 0。
- dist/rc7/bundle1/desktop/result.log 802e99aab661：校验 ZIP/NSIS 摘要，按包内候选镜像 ID 运行，RC.7 解包桌面、双成员隔离、MemOS、文件工具交付、群聊接力、IM 重启自动重连、游标 15→19、撤权与离职通过。模拟身份和模型，非实际安装。两组隔离项目已回收。

- `dist/rc7/bundle1/dual/result.log` 0aab54185f9a：通过包外 verify_rc6.py 指定 RC.7 ZIP 摘要和 DE_RC7_PACKAGE=1、DE_RC7_ROTATE=1，退出 0。复用同一测试证书层 f9b483e8c92a，Chrome 接管 05828fa22d68 → 31af149cd643 与故障回退 2ab3319d4579，换钥后模型/记忆/KB 请求、撤权、积压接续 10 条唯一消息，receipt.json 已独立回读。双节点同引擎，不算异机。

### RC.7 小时级稳定性回读与独立安装验收准备

原进程 proc_26e5910f3a22 退出 0，未重复启动。dist/rc7/stable-hour1/result.log 1bd9ace3b64d，dist/rc7/derc4723af5d209f7f.jsonl f80155c51b48。stability_receipt7.py 离线复核通过，6 项异常输入回归通过。双动态员工低频稳态 3601 秒、32 轮，全程 3680.047 秒；74 个不同原消息对应 74 个唯一回复，73 正常、1 明确中断，稳态轮询 P95 3062 ms，Edge 积压 5078/5079 ms。两容器采样峰值 226.89/173.27 MiB，数据增长 322368/287449 字节。模拟模型与身份，非生产容量结论。原项目和节点容器、卷、网络检查为空。

独立 Windows 工具包仅使用 dist/rc7/WeyAi-IM-RC7-Windows-QA-r2.zip（433717b4622ce0a795e51d68b2e6add4b82ce46364678f8227e4f677343ac34c），早期版本默认参数错误已替换。包内安装器与 RC.7 ZIP 一致，PowerShell 5.1 解出工具核对原载荷 73 项通过，拒绝错误安装器和非干净环境。此机正式 RC.5.4 正在运行，未安装 Windows Sandbox，Hyper-V 枚举权限不足，未执行本机安装或卸载。

唯一下一动作：需要获准的独立干净 Windows x64 环境进行真实安装、启动、重启与卸载回读。独立 Linux 异机按此前要求暂缓，不计通过。v2.0.0 尚未冻结或签发。