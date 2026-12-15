# DE-Server 员工发布页

`GET /admin/employees/{employee}/release` 是管理员核对**一个已签名候选发布**的入口，不是草稿编辑器。先确认企业、员工、主机、配置版本，再展开摘要检查运行时包、员工包及目标绑定。给定配置库时，页面核对本企业已批准快照与当前候选摘要，然后显示它与前一修订的业务字段差异；没有权限时不回传这些内容。安装状态与 IM 在线证明分开。

| 当前身份 | 可以实际做什么 |
|---|---|
| 本企业发布者 | 查看、批准页面上所见的发布摘要。审批后重新从服务端读回批准人。 |
| 本企业部署员 | 在发布已批准后点「部署到登记主机」。已有派发记录时入口为「核对目标安装」，不另开一次安装。 |
| 本企业只读成员 | 查看部署结果，不显示写操作。 |
| 其他企业或未认证用户 | 返回 404 或 401，不展示候选内容。 |

**接入方式。** 在受信的控制面启动处使用 `admin_web.admin_api(control, resolve, configuration_db)` 替代只提供 JSON 的 `local_api`；原 JSON 路由保留。发布和部署提交继续调用同一个 `Control.action`，由原账本判定实际权限、版本和幂等。浏览器端不提交企业、角色、主机地址或安装脚本。当前管理页只接受该监听器的精确回环 Host、写入只接受同源表单；无第三方资源、表单不含凭据，不把凭据放在 URL、JS 或存储中。每次请求须由可信入口提供 Bearer 并重新解析；它没有自助登录、跨源反代或生产 IAM 配置。Docker 实验服务已在源码上选用此入口，未为此开放宿主端口。直接双击 HTML 只会看到未连接说明。

**验证命令**（`WeyAi-DE` 根，Windows Python 3.11+、`cryptography`、`websocket-client`、本机 Chrome；无需外部模型）：

```text
python -IB -X utf8 qa/validation/release-web/test_page.py -v
python -IB -X utf8 qa/validation/server-release/test_gate.py -v
python -IB -X utf8 qa/validation/release-web/browser_run.py --review-only
python -IB -X utf8 qa/validation/release-web/browser_run.py
```

**不带参数会在本机 WSL2 新建一次隔离安装，而非只读检查。** 需要现有 `Ubuntu-22.04`、systemd、OpenSSH、本地冻结制品及支持 `noswap` 的 tmpfs。不会启动 Docker Desktop，不连接外机。已实跑 `PASS RELEASE_WEB_TO_LOCAL_TARGET`（退出 0）：在真实 Chrome 从两处配置差异批准，目标在批准后仍为空；部署员点击下发后，经 WSL 私有回环 SSH 安装，独立读取目标发布文件摘要并运行已安装的 CLI，版本为 `0.2.3-alpha.3`。再点「核对目标安装」，实际安装命令累计仍为一次。只读成员刷新、原 JSON 接口和 SQLite 账本均读到同一发布结果；IM 在线状态未核实。退出后确认 scope、cgroup、挂载命名空间、临时 Chrome 目录和账本均已释放。本轮不含 IM 私聊、真实 IAM 或独立虚拟机重启。

`--review-only` 不向任何主机安装：从冻结包和已批准配置读取真实版本；仅以先前的登记标识建立一次性账本，不导入旧批准。用独立浏览器上下文模拟 A 发布者、部署员、只读成员及 B 发布者；查看两处差异，点击批准，核实数据库后再确认部署员出现动作。临时浏览器资料、token 和账本随测试结束销毁。只覆盖上述页面流程，不验证草稿保存、SSH 交付、线上设备或真实组织身份。
