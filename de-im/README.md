# DE-IM｜T02 重放

**较早私聊回合的当前成员证明（可选）**：[单条 GET、绑定与引用核对](../qa/validation/tenant-prior-turn/README.md)。只对授权的负责人返回比对摘要，不发言，不替管理账号读取。

**受控员工换机（可选）**：[签名意图比较原代次、更新及回执同事务](../qa/validation/tenant-handoff-intent/README.md)。租户信任锚需独立配置；不更改共享实例。

**原生投递标识（可选）**：[回执与消息/outbox 同事务，按当前群成员资格查证](../qa/validation/tenant-result-reply/README.md)。仅隔离试点。

**单群只读续读（可选）**：[读取端条件与代次规则](../qa/validation/tenant-group-resume/README.md)。在同一查询内校验当前成员与原代次，不为旧游标补发新授权。

**Web 本地位图**：[同构建 PNG 预览/保存迟到、对象 URL 失效及撤员实测](../qa/validation/tenant-bitmap-lifetime/README.md)，常规 CSV 验证另计。

**Web 本地聊天附件（可选）**：[原版聊天卡片预览、保存及撤权验证](../qa/validation/tenant-attachment-web/README.md)，需配套本地附件服务端补丁。仅 CSV 路径已在本机真实浏览器验收。

**本地聊天附件读取（可选，尚未启用生产）**：[实时群/私聊成员鉴权与兼容边界](../qa/validation/tenant-local-attachment-read/README.md)。不直接公开上传目录；受保护下载需当前会话和企业，Web 预览及 R2 另验。

**群写入口可见性（可选）**：[成员/企业隐藏和事务内撤销](../qa/validation/tenant-group-write-scope/README.md)。在双版本补丁后应用 `employee-group-write-scope.patch`；不能替代写事务内校验。

**双版本群文本写入（可选，不兼容仅单版本的群员工写入端）**：[依赖顺序、事务与验收](../qa/validation/tenant-conditional-commit/README.md)。仅隔离试点，未部署共享服务。

**只读候选版本（可选试点）**：成员表时钟和群消息时钟由同一原生查询读取；未安装版本接缝不得回退。见[依赖、语义与验收](../qa/validation/tenant-candidate-recheck/README.md)。

**单群增量事件（显式可选）**：[受限读取补丁](patches/employee-group-events-read.patch)须在现有成员读取补丁之后应用。按实际运行身份与当前成员关系逐条读取，不作已读写入或员工回复。[验收与范围](../qa/validation/tenant-route-observe/README.md)。

**单群成员观察（可选下游补丁）**：[只读路由](patches/employee-group-membership-read.patch)仅返回当前员工本人在一个群的成员事实，不返回名单，不授予发言权。[真实 Cumora 与 SQL 回读](../qa/validation/tenant-group-membership/README.md)。

从 `D:/Project/Work/Wey-Work/WeyAi-DE` 运行，先用已保留的本机专属缓存；[结果、身份层级与未验证项](../qa/evidence/m0-im/README.md)。

```bash
python de-im/verify-evidence.py                 # 只读，无网络、无副作用
PYTHONIOENCODING=utf-8 python de-im/run-t02.py # 新建一次性测试数据库，产生新的 run-*.json，不替换最终证据指针
```

`run-t02.py` 用干净环境调用 `wsl -d Ubuntu-22.04 -- env -i PATH=/usr/sbin:/usr/bin:/bin LANG=C.UTF-8 timeout 145 unshare --mount --propagation private --net --pid --fork --kill-child --mount-proc bash de-im/isolated.sh`。只支持本机具有以上 namespace 能力、已有 PG16 与 Node v24.14.1 的 WSL 发行版；不要改用现有数据库。新网内只有 lo，固定端口永远不发布给宿主；终止时会连同子进程、tmpfs 一并回收。`isolated.sh` 在独占库上真实执行：

```bash
node --import tsx --test --test-name-pattern='runtime: /context enforces tenant and conversation membership' server/src/__integration__/runtime-server.test.ts
node --import tsx t02-host.ts  # 由测试宿主启动独立操作者/人类、设备客户端；未启动模型
# 独立 psql 进程在同一临时数据库：
psql -X -v ON_ERROR_STOP=1 -h "$PRIVATE_SOCKET" -p 35432 -d t02_test -tA -f de-im/readback.sql
```

源码与依赖只在**准备阶段**访问官方公共源；运行阶段没有出站路由、不读个人 `.env`。无企业模型凭据；仅生成随机的进程内占位以满足固定上游的 `required('OPENAI_API_KEY')`，未设模拟模型服务。`materialize.py` 重核所有选中源码文件与 npm tar，并核验四个 Ubuntu deb 的 SHA-256 再展开到新 tmpfs；不会运行 npm 生命周期脚本，也不安装/升级主机包。

## 冷准备（不是业务命令）

实际普通 `git clone --depth=1 --single-branch --branch v0.18.10 ...` 在 65s 超时（124）；按 SHA 的 codeload tar 在 125s 未下完（curl 28），未拿残片构建。官方 partial clone **exit 0**，但批量 sparse checkout 超时（124）；同一 checkout 的再次尝试因暂存区锁退出 128，未删除锁。改用该 Git 树对象列出 blob，按 SHA 访问官方 raw 文件并核对本地 `blob <size>\0<bytes>` 对象 ID，成功。匿名官方 GitHub API 复核 tag 是 annotated unsigned，并指向锁定 commit。未使用镜像仓库或凭据。

```bash
# 在冷目录准备（已有相同缓存就不要重复 clone）：
mkdir -p de-im/.t02-cache/deb qa/evidence/m0-im
GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=NUL GIT_TERMINAL_PROMPT=0 git -c credential.helper= -c core.autocrlf=false clone --filter=blob:none --depth 1 --no-checkout --branch v0.18.10 https://github.com/yetone/cumora.git de-im/.t02-cache/upstream
git -C de-im/.t02-cache/upstream rev-parse 'v0.18.10^{commit}' 'HEAD^{tree}'
python de-im/prepare.py source
python de-im/prepare.py npm
# 仅当固定 drizzle-orm tar 单流下载超时时：
python de-im/locked-range.py && python de-im/prepare.py npm
```

固定 `package-lock.json` 核验后解析其服务端依赖闭包；依据官方 registry URL 或只读 npm content-addressed cache 取包，坚持 SHA-512 匹配。初次拿到 245 项、缺 `drizzle-orm@0.45.2`（curl 28，单流再次 260s 超时）；官方支持 Range，分片拼回后验证 1,223,890 字节，再运行最终 246 项全过、exit 0。源码/包明细分别见 `qa/evidence/m0-im/{source,npm}-receipt.json`；`via=local` 是最后一轮的来源，不等于最初离线就全有。

本机没有 Redis server 包，未装包。按 WSL 的 `apt-cache show redis-server redis-tools libjemalloc2 liblzf1` 的官方包记录核 SHA-256，使用 `https://archive.ubuntu.com/ubuntu/` 与下列路径；存放在 `de-im/.t02-cache/deb/`。`curl.exe -q -fsSL --max-time 240 URL -o DEST`，前三个依原名，redis-tools 存 `redis-final.deb`。首次短超时的文件、未通过 TLS 的备选均不参与运行。

- `pool/universe/r/redis/redis-server_7.0.15-1ubuntu0.24.04.5_amd64.deb`
- `pool/universe/j/jemalloc/libjemalloc2_5.3.0-2build1_amd64.deb`
- `pool/universe/libl/liblzf/liblzf1_3.6-4_amd64.deb`
- `pool/universe/r/redis/redis-tools_7.0.15-1ubuntu0.24.04.5_amd64.deb`

本机克隆的 Git 对象、不可变依赖 tar 和运行所需缓存位于 `.t02-cache/`，不应提交。报告和脱敏回执不依赖服务仍在运行。
