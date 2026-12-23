# WeyAi-DE 2.0.0 · 在线发布

以 F01 为功能基线。`release.json` 为线上发布构件标识；`freeze.json` 是历史 QA 锁定记录，不代表生产配置。生产镜像以部署端 manifest 引用，核验时比对其 config.digest。沿用兼容的 IM、成员网关和 Edge，不替换业务存储。版本检查工具兼容旧控制端协议。

- 管理入口 https://de.weytoken.com/admin/ ，服务器管理 `/admin/servers`。先更新受控代理、控制端和可选版本；现有员工按原身份逐一预检、暂停、快照、切换、恢复，验明实例和授权后再调整新员工默认版本和接入包。状态未知时停止，不强制拉起。生产连接信息、运行快照、二进制不提交仓库。
- Windows x64：使用同一 appId，手动运行 `WeyAi-IM-Setup-2.0.0.exe`，先从托盘退出旧客户端。交互安装启用目录选择；静默更新可能跳过目录页。未进行 Authenticode 签名，不建议绕过组织策略。不要将旧版 QA 企业配置导入线上版。
- 构建：按 `de-im/upstream.lock.json` 导出 LF 源码并按锁文件准备依赖。执行 `node de-im/client/desktop.mjs <dir> https://de.weytoken.com - 2.0.0`、`py -3 -IB de-im/client/brand.py <dir>`、`node de-im/client/renderer.mjs <dir>`。在导出目录设置 `VITE_CUMORA_API_BASE=https://de.weytoken.com`，执行 `tsc -b`、`vite build`；再用 `de-im/client/stage.mjs` 暂存并用 electron-builder 25.1.8 打包 NSIS x64。结构检查 `py -3 -IB qa/validation/im-client/nsis-directory.py <exe>`；不能代替目录实装。`pc200-online.cjs` 在隔离数据目录验证线上登录发起，不提交用户凭据。
- 验证范围：安装包内 73 个文件与打包目录一致，含目录页；自选路径实际安装、纯净环境卸载、真实付费推理仍未验证。迁移开关保持现网原有策略。未将 RC.7 升级演练 ZIP 改名为正式离线包。
