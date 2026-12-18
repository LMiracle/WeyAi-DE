# WeyAi DE 2.0.0-alpha.1｜内部离线安装演练

**仅限隔离验证，不是正式发行。** Windows x64 服务主机需 Docker Desktop Linux containers（desktop-linux、Compose v2.24.4 以上）及 Python 3.11+。客户端 EXE 不需 Python。包内有 IM、Worker、Server、含 Web 的 Member 镜像，不含真实账号、业务数据、模型权重或证书。离线指无需拉取镜像，非离线推理。安装器未签名且绑定测试域名 im.qa.invalid，不能作为正式登录客户端。预演模式禁止开启新 SSO，必须另行配置注册域名并重新构建可登录版本。

先从独立可信渠道核对整个 ZIP 的 SHA256，再解压到新的私有目录；不要覆盖旧版。文件清单只能校验完整性，不能替代签发。不要双击内部 CLI 脚本或直接执行 candidate.py。Windows 终端在解压根目录运行：

```cmd
Start.cmd check
Start.cmd load
Start.cmd up
Start.cmd init-admin
Start.cmd verify
Start.cmd stop
```

管理员账号 admin，首次密码仅本机终端输入两次，至少 12 位。管理 http://127.0.0.1:18871/，Web http://127.0.0.1:18872/；健康检查要求匿名 API 401、回调拒绝 409。端口冲突先停下核实，不停止其它项目。默认项目 de20pkg。stop 保留卷和密钥；不要执行 down -v。勿将 .de16 目录或已初始化目录回传或打入新包。

## 冷备份和恢复（同一台受控主机）

先停止所有写入，记录原包和镜像清单。在 stop 后运行 `Start.cmd pack --backup de16backup-20261218qa01`（每次改用唯一名称）。另用受控存储备份 `.de16/de20pkg` 全目录。Docker 备份卷及其 complete.json、原目录、独立摘要与凭据必须一起保护，勿泄露。恢复前从可靠副本将该目录原样复制到 `.de16/de20pkgrestore`，保留原目录供绑定核对，目标项目必须完全不存在。

```cmd
Start.cmd restore --backup de16backup-20261218qa01 --project de20pkgrestore --port 18881
Start.cmd up --project de20pkgrestore --port 18881
Start.cmd verify --project de20pkgrestore --port 18881
Start.cmd stop --project de20pkgrestore --port 18881
```

原栈和恢复栈不可同时处理业务。恢复中断保留现场，不重复覆盖。未产生新写入才可切回原卷；已产生新写入时必须先停写，以最新备份另建恢复栈，核对历史、附件和计量后再切换。此工具不自动删除任何项目或备份。