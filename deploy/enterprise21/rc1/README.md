# WeyAi-DE 2.1.0-rc.1 · 本地 QA 候选

仅限受信 Linux x64 Docker Compose 隔离验证。非签名发行包，勿覆盖存量环境。先用外部 SHA256 校验 ZIP，解压后运行 `sha256sum -c SHA256SUMS`、`bash stack.sh load`。动态部署先升级控制端，再部署节点。企业现有身份凭据只读挂载自 DE_NODE_HOME/repo-keys，按企业 ID 命名 .token 文件，确保仅服务 UID 可读。默认不包含凭据、生产数据或 Repository 服务。沿用兼容 IM/Member 和引导工具，附带未签名 Windows IM 2.0.0 安装包，连接正式域名，不用于本地模拟登录。此包为新部署基线，不包含旧版员工升级源。版本及源码哈希见 release.json。