# v1.6 Linux 单员工服务

从仓库根目录构建，必须已有本地 `weyai-de-lab-r1-worker:local`（Python 3.12）与 `weyai-de-lab-r1-im:local`（Node 24），Linux amd64。仅从两镜像提取运行库和可执行文件，最终 scratch 镜像无 shell。Docker Desktop 使用自带 docker driver，勿用需拉取基础镜像的远端 builder。构建依赖工作树中未提交的 v1.3 resident 和 group 路由，不能只打包已提交文件。

Excel 依赖只在构建机器准备，必须使用空的 `dist/enterprise16-deps` 目录；容器无需安装 Python 包。执行时提供可写的 `/tmp` 内存盘（Compose 已配置）。

```sh
uv pip install --offline --target dist/enterprise16-deps openpyxl==3.1.5 defusedxml==0.7.1 et-xmlfile==2.0.0
docker buildx build --builder desktop-linux --network=none --pull=false --load -t de-worker16:local -f de-client/enterprise16/Dockerfile .
docker buildx build --builder desktop-linux --network=none --pull=false --load --target tests -t de-worker16-check:local -f de-client/enterprise16/Dockerfile .
docker run --rm --pull never --network none --read-only --tmpfs /tmp:rw,nosuid,nodev,noexec,size=32m --cap-drop ALL --security-opt no-new-privileges de-worker16-check:local
```

原生 Linux：Python 3.11+、Node 现代版本在 PATH，`python3 -B de-client/enterprise16/worker16.py`；`python3 -B qa/validation/v16/test_worker16.py -v`。测试为隔离本机 HTTP 协议夹具，真实执行 Python、Node 路由和 SQLite，不证明 Cumora/Ollama 联验。

## 部署

私有 internal 网络，禁止公开端口或挂载宿主 socket。每实例一个新专属持久卷挂载 `/data`，UID/GID 10001，可用 `--read-only --cap-drop ALL --security-opt no-new-privileges`。原生目录可设 `DE_DATA_DIR`。卷含明文 IM 令牌、档案与账本，需私有权限、加密存储与受控冷备；勿共享、回滚或从空卷重建活跃员工。Linux flock 防同卷双开。异常中断留下孤立目录或丢失账本时拒绝启动，须停机核对恢复。不可依靠本地预算防御有卷写权限的管理员。

- `DE_INTERNAL_TOKEN`：内部控制令牌，建议随机 32 字节以上的 hex 字符串。`DE_IM_URL=http://im:8080`，不含 `/runtime`；`DE_MODEL_URL=http://ollama:11434`，不含 `/api/chat`；`DE_MODEL_NAME=qwen2.5:1.5b` 为默认值。仅连接回环、RFC1918 或 ULA 地址，支持单标签服务名、host.docker.internal，服务端必须由部署方信任，Ollama 禁止云推理、预装模型，不自动拉取。
- 仅明确授权时设置 `DE_MODEL_PROVIDER=openai`，`DE_MODEL_URL=https://授权域名/v1`，`DE_ALLOW_EXTERNAL_MODEL` 必须等于完整基址（无尾斜线），且必须给出 `DE_MODEL_NAME`；可设 `DE_MODEL_API_KEY`。自行挂载可信 CA 文件并设置 `SSL_CERT_FILE`（scratch 无 CA 集）；不跟随重定向。此授权适用于该实例所有工作，包括群文本、岗位档案、私聊记忆与最近上下文；群聊不发私聊记忆或上下文。不支持按消息审批、金额结算或计费保证。已有绑定禁止切换提供方/模型/端点。

## HTTP 8080

`GET /health` 仅进程存活。以下均 POST JSON（上限 128 KiB），`Authorization: Bearer <DE_INTERNAL_TOKEN>`。成功返回 `{ok:true,status,used,employee?,limit?,errorCode?}`，状态 `idle/running/paused/fault/retired`。鉴权失败 401，拒绝 400，内部异常 503。不要向终端用户透出控制接口。

- `/activate`：`{tenant,employee,workspace,group,direct,owner,computer,assignment,token,profile,employees:[{id,name,role}],contact,expires}`。`owner` 为目录成员 ID（按 enterprise16 原生群规则映射到 Cumora uid）或原生 uid，`token` 为该员工 runtime JWT，`expires` 是 Unix 秒。`profile` 必填 `name,role`，可选 `soul,agent,memory,rules` 字符串与整数 `limit` 1–100（默认 100）；旧档案内部占位 owner 不参与鉴权。激活校验 IM 群绑定并跳到群和私聊末尾。同绑定可仅变更 token、expires 续期，保留预算及暂停状态；需控制面在 JWT 到期前更新。
- `/route`：仅 `{employees,contact}`，最多 64 人，包含自身，contact 为其中一人 ID 或 null。名称/角色须符合 v1.3 别名规则。路由使用真实群成员交集。
- `/pause`、`/resume`、`/state`、`/retire`：`{}`。控制操作串行等待在途轮次，暂停不撤销已经发出的请求。恢复跳过暂停期积压；异常进入 fault 后排查再恢复。退休关闭本地处理并清除档案、JWT、账本，保留已退休 ID 防复用，另一个全新员工可入驻；IM 撤权由控制面另行完成。

群走纯文本条件提交，负责人私聊通过 `/runtime/cli` messages/reply 并回读。私聊单个 XLSX 或 UTF-8 TXT、MD、CSV、TSV 附件（最大 512 KiB）通过本人 runtime JWT 和消息 ID 读取；按原消息编号保存，不用外部文件名作路径。表格整列合计使用十进制运算；单工作表 XLSX 首行为列名，使用“按区域汇总金额，降序排名并回传 Excel”这类明确指令，引用原消息回传仅含结果的新工作簿，选中列不接受公式。其余文本附件问题限 3800 字符，送本地模型。外部模型禁用附件处理。不启用 WSL、脚本或网页工具。预算按模型请求次数计，发送前持久占位，超时也不退款，消息去重并非可靠重投。私聊沿用 CLI 历史窗口，缺序拒绝；群与私聊共用单轮串行队列，慢模型可能延迟控制请求。服务不会代为创建账号、同步成员或刷新 JWT。
