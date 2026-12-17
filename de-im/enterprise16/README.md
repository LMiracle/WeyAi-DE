# Enterprise16 · Cumora 离线单实例

独立验证：仓库根执行 `python -B qa/validation/v16/test_im16.py`。仅限 Docker Desktop desktop-linux。测试在 --network=none 容器中运行真实 API，重新创建容器并复用独占卷；不发布端口。构建上下文必须为 `de-im`，不是仓库根。部署对接使用 Org16 全局唯一人员 ID（32 位 hex）确保 worker `boot.owner` 与原生 DM author_id 一致；同名异租户的旧局部 ID 仅用于成员侧兼容，不作为 worker owner。独立成员入口展示最近 100 条，页面可下载文件，上传走 JSON API。配对后若原生设备凭据未保存即崩溃，重试返回 409，须人工核对，不自动创建替代设备。设备凭据保存在专用卷的 PostgreSQL 中，须限制卷和备份访问。

仓库根目录：`docker build --network=none --pull=false -f de-im/enterprise16/Dockerfile -t <本轮镜像名> de-im`。依赖本地 `weyai-de-lab-r1-im:local`，无需联网安装。仅接独占 internal 网络，不加 ports，`--restart unless-stopped --stop-timeout 30 -v <专属卷>:/state -e DE_INTERNAL_TOKEN`，建议高熵 32 字节随机令牌，单卷单实例。不要复用旧实验卷。容器内 HTTP 8080，GET /health；员工原生 JWT 使用同端口 /runtime/*，X-Company-Id=workspace。不要将管理或 runtime 路由反代到用户侧。

独立入口 GET /；普通成员使用 Authorization: Bearer <原始成员token>，POST JSON /member/me {} → {tenant,member,name,department,people:[{id,name,role,status}]}；/member/history {employee?} → {rows:[{id,author,body,quote,files:[文件名]}]}；/member/send {employee?,text,file?:{name,mime,dataBase64}} → {id}；/member/download {employee?,mid,index} → {name,data} (base64)。employee 空为企业群，私聊限 owner。身份来自本地凭证哈希，不依赖 DE-Server。只代理 / 与 /member/*，使用 TLS，不传内部令牌。

管理端 Bearer DE_INTERNAL_TOKEN，POST JSON /sync {tenant,name,members:[{id,name,department,active,credentialHash?}]} 全量快照，credentialHash 为成员 token 的 SHA256 小写 hex；遗漏、停用或无摘要均禁止独立登录。/enroll {tenant,employee,name,role,owner} → {workspace,computer,assignment,token,group,direct}，同一绑定可重取 JWT；员工 ID 由 Fleet 全局唯一生成。/retire {tenant,employee}。/send /history /download 与成员版相同，加 tenant,member。DE-Server 负责鉴权和及时推送停用快照，不向成员发管理凭证。已断开的 DE-Server 不能推送新撤销。
