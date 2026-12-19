# WeyAi-DE 2.0.0-beta.2 · 内部离线演练包

Linux amd64，Docker Engine + Compose v2 或更高、bash、openssl、sha256sum、unzip。仅供隔离测试，不是生产发行或现场 SSO 包。不带密码、客户配置、模型权重、邀请或私钥。请先从包外受信渠道核对整个 ZIP 的 SHA-256，解压到新的私有目录。不要在共享目录或已有生产栈运行。内部 SHA256SUMS 不能替代外部认证。

```bash
export DE_PROJECT=debeta2local
bash stack.sh check
bash stack.sh load
bash stack.sh init
bash stack.sh up
bash stack.sh admin
bash stack.sh status
bash stack.sh stop
```

首次运行 `init` 生成随机凭据，`admin` 设置管理员密码（至少 12 字符，账号 admin）。停止不删卷；重新启动只运行 `up`。默认本机入口 19771 管理端、19772 成员端；首次初始化前可设置 DE_SERVER_PORT 与 DE_MEMBER_PORT。备份时同时保管 `$HOME/.local/state/weyai-de/$DE_PROJECT`、项目数据卷及独立 wrap 卷。缺失状态时不要重建密钥覆盖旧卷。

本包按摘要导入 4 个镜像，启动 server、member、im 及两个空闲 Worker。默认拒绝未登记 SSO；要做真实客户部署还需可信域名、TLS、独立身份及模型授权。Windows 安装包未签名且内置测试配置公钥，不要发给客户。bin/ 下的节点与安装器不自动执行，也不接管现有宿主服务。节点许可、业务数据迁移、正式签发、异机和实际模型验收不在本包范围。
