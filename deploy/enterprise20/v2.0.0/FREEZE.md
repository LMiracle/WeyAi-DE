# WeyAi-DE v2.0.0 功能冻结单 · F01

2026-12-23 · **功能冻结，未签发，未上线，待集中验收**。冻结的是已验证的 RC.7 行为和不可变输入，不是把 RC.7 改名为正式版。

## 冻结对象

- 本地 Git 分支 `freeze/v2.0.0`，提交 `c713624f79d71470b1c2b3293c65b0abcb745fb8`，源码树 `2198bfd51b5e6458da610e3807239b4ae2c98196`，基线 `5c55f3bbd578631832650c2bb17aebd85601836d`。独立工作树创建，不包含主工作区未跟踪的 LAN 示例、旧部署说明、PDF 或截图。
- 内部源码归档 `dist/freeze-v2.0.0/source.zip`：1874 个文件逐个与 Git 对象核对，无差异。SHA256 `1a1d513988cd1779ecc058eaefcee5a9f2b1a00b89c687caf77569db59553116`。此归档仅内部留存，不随客户介质发布。
- 回归介质 `dist/WeyAi-DE-2.0.0-rc.7-qa.zip`，SHA256 `8d4b3f48609f1262e44335b2ee7ed80a2434c758ae21a26fce72300a9b4c18c6`。包内 25 项。基础员工是 RC.5.4，必须升级到 RC.7 后才能核验暂停防重放，不得将升级起点当作新员工生产默认版本。
- Windows 验收包 `dist/rc7/WeyAi-IM-RC7-Windows-QA-r2.zip`，SHA256 `433717b4622ce0a795e51d68b2e6add4b82ce46364678f8227e4f677343ac34c`。未签名，只用于独立测试机。

| 组件 | 冻结 ID（完整摘要见 freeze.json） |
|---|---|
| server | `sha256:ccbced9b501f` |
| im | `sha256:e93c764058b8` |
| worker | `sha256:bdd4848358ac` |
| member | `sha256:e7b9598a460e` |
| candidate | `sha256:bd96060a1baf` |
| DE-Node linux/amd64 | `95cedb76b2fb` |
| WeyAi IM Windows x64 RC.7 | `1804123e1ae3` |

## 证据与边界

本次独立检出后，Go vet 通过，Linux Node 用 trimpath 重建，摘要与包内完全一致；变更 Python、JS、Shell 语法及 Git 差异检查通过。没有声称其余镜像或 PC 均从该提交重新构建。离线复核 8 份历史原始证据，覆盖混合部署与升级、桌面和 IM、迁移回退及换钥、暂停与维护恢复、小时级稳定性。双节点共用 Docker 引擎；身份、模型和 KB 为测试服务，双节点 Worker 含独立测试证书层。稳态 3601 秒，74 条原消息对应 73 条正常回复和 1 次明确中断。详见 `deploy/enterprise20/rc7/VALIDATION.md`。

## 冻结后规则

仅处理阻塞验收的数据丢失、权限越界、重复执行、部署/恢复不可用及其他确认的发布阻塞问题。新需求转后续版本。任何修复从本提交派生，保留旧包和证据，重新构建并按影响范围联验，生成新编号；不得原地替换 F01。独立 Windows 安装/卸载、独立 Linux 异机部署均暂缓，未计通过。真实供应商、生产负载、付费及生产环境均不在本轮授权内。

## 恢复和放行

源码回看用 `git worktree add --detach <新目录> c713624f79d71470b1c2b3293c65b0abcb745fb8`，勿重置主分支。离线核验：`py -3 -IB deploy/enterprise20/v2.0.0/verify.py dist/freeze-v2.0.0/src dist`。核对包外 SHA256 后在隔离 Linux 执行 `bash stack.sh check`。恢复仅限同版本，先暂停并创建当前保护点，隔离验卷后比对；授权或身份不一致禁止切换。只在旧实例已停且目标可确认时接管，不直接重放旧账本。异常时保留三卷与回执，状态不明禁止双启。详见包内 README。

正式介质需另行锁定默认员工和正式 PC 配置、补验或明确接受未验项、批准签发与发布。当前不创建正式标签，不推送，不触碰线上服务。
