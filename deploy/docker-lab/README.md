# 本机数字员工实验机

**用途：** 在 Docker Desktop 的 `desktop-linux` 引擎中，验收「DE-Server 批准并安装 → 负责人在 Cumora 私聊 → 已安装的 DSH 回复 → 仅重启员工后继续对话」。这里没有公网入口或浏览器界面；走原生 IM API。模型是限于两笔合成金额的本地 SSE 对端，不是外部大模型。容器重启不是 Ubuntu 整机重启。

以下命令在 `D:/Project/Work/Wey-Work/WeyAi-DE` 执行。三份配置共享项目名 `weyai-de-lab-r1`；不要用 `--remove-orphans` 或 `down -v`。不得直接执行输出私有配对记录的 `im-client pair`。

| 操作 | 入口 | 副作用 |
| --- | --- | --- |
| 检查当前发布、归属、容器与 IM 依赖 | `python -IB deploy/docker-lab/lab.py status` | 只读，不触发审批、安装或私聊 |
| 建立专属卷，启动发布端及 IM | [卷核验](lab_resources.py)、[发布端](release/README.md)、[IM](im/README.md) | 仅实验资源。安装必须走 Server；不要自行在卷中拼装文件 |
| 启动已批准的员工 | `python -IB deploy/docker-lab/lab.py start` | 仅当 Server 返回 `installed_verified`、同一接收目标且有批准人，才核安装树、私有配对、启动 worker。不会代替管理员审批，或重新创建已有容器 |
| 查看员工运行环境 | [worker 说明](worker/README.md) | 提供只读状态、隔离方式、离线镜像构建入口 |
| 发两条私聊并做一次容器重启 | `python -IB deploy/docker-lab/lab.py accept --evidence qa/evidence/docker-three-end-<本次16位小写十六进制标识>` | **会发消息**。首条由 `A-backup` 发给 `A-sales`。取得引用回复后只重启 worker，在原会话发第二条；本轮使用已分配的证据目录，不新建目录绕过已存在的 `*.claim.json` |

**本轮已验实例：** [发布、两次私聊、容器重启和重复部署对账](../../qa/evidence/docker-three-end-e72006a56d425762/README.md)。只想看结果，不要用 `accept`，运行 `python -IB -X utf8 deploy/docker-lab/readback.py qa/evidence/docker-three-end-e72006a56d425762 --live`。断开实验机后可以去掉 `--live`。

**判读：** `status` 的 `deployment` 只说明安装，不代表员工在线。业务验收另核负责人自己的认证历史、原生引用、员工 DSH 退出、PostgreSQL 消息正文摘要、设备与分配记录、新进程和最近在线时间，以及本地模型实际调用增量。`last_seen_at` 的推进表示设备发生新的 IM 活动，不能单独证明某个心跳 HTTP 请求。

**遇到失败：** 先看原目录的 `*.accepted.json` 和 `*.readback.json`，结合 IM `history`、固定[只读 SQL](observe_dialog.sql)与 worker 公开事件核对；有 claim 但没有回执不等于未发。不要重复发问、换员工、重新签包或删除卷来换取 PASS。未运行的实验不计入正式验收；当前进度以[首期开发计划](../../docs/plans/2026-12-07-WeyAi-DE首期开发计划.md)为准。
