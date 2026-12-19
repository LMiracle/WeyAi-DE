# DE-Node · v2.0.0-alpha.3 内部联验

定位：受 DE-Server 管理的 Linux amd64 节点，只做注册、签名上报和心跳。不是远程安装工具，不接受任意 Shell。新入口只在 TLS 管理端工作，不能通过 HTTP 局域网演示代理分发邀请。当前五席位旧环境保持原样。

## 运行

1. 使用本版本 DE-Server 镜像。除现有管理端环境变量和持久化 `/data` 外，设置 `DE_SERVER_TLS_CERT`、`DE_SERVER_TLS_KEY`、`DE_SERVER_CA` 指向容器内受信证书链、私钥及 CA 文件。健康检查默认使用 `https://127.0.0.1:8080/health`，否则以 `DE_SERVER_HEALTH_URL` 指定匹配证书的本机 HTTPS 地址。保持管理端账号初始化方式不变，不复用试用数据库。不要关闭证书验证。
2. 超级管理员登录 → 选择企业 → 部署节点 → 填写名称 → 生成并下载邀请文件。邀请有效 10 分钟，使用私密渠道传送。不得把邀请内容放入命令行、工单、聊天或日志。
3. 以独立服务用户在 Linux 上准备 0700 的状态目录和 0600 的专用邀请文件。将二进制放在 `/usr/local/bin/de-node`，CA 放在 `/etc/de-node/ca.pem`，使用 `/etc/de-node/server.env` 配置 `DE_NODE_SERVER=https://实际主机:端口`。仅在获准的测试节点安装 `de-node.service`，不要为查看版本把普通用户加入 Docker 管理组。
4. 前台试运行：`/usr/local/bin/de-node -server "$DE_NODE_SERVER" -state /var/lib/de-node -ca /etc/de-node/ca.pem -enroll /var/lib/de-node/enroll.json`。成功后专用邀请文件删除，状态目录保留私钥和发送序号。默认不披露管理 IP；需要时仅用 `-ip` 指定本机获准地址。无权读取 Docker 版本时显示不可用。停止前台服务用 Ctrl+C，systemd 模式用 `systemctl stop de-node`。
5. 刷新节点页面，核对主机名、CPU、内存、磁盘、Docker 版本和最后心跳。上报间隔 15 秒；停报 45 秒后刷新应离线，再次启动保持原节点 ID。撤销后旧密钥应被拒绝。节点离线与员工离职不是一回事。

## 已运行验证

- 管理端新增 4 项，含原功能 26 项回归首次有一次超时，完整复跑通过。Go Linux vet、构建及帮助入口成功。
- 测试镜像 `weyai-de16-server:node20`，摘要前缀 `3aa2fc5db0cf`；节点 `dist/node20/de-node`，SHA-256 `68c78801566b872135a61f3e82b3e723558336c5e120df64b50101e63426cb99`。
- 仓库根 `py -3 -IB -u qa/validation/node20/register.py --fixture isolated --offline`：隔离 Docker TLS 注册、真实内核和主机名、跨企业不可见、超时离线、重启、重连、撤销通过。
- `node qa/validation/node20/real-ui.cjs`：Windows Chrome 创建测试企业并取得实际下载文件，在 WSL Ubuntu Linux 上运行同一 Go 程序。网页与 Linux 侧 Docker 29.6.1 一致，第二次上报后数据库仍一条，网页撤销后新上报被拒。独立测试容器已清理。
- N2 技术预验：`qa/validation/node20/engine.sh` 在一次性内部网络上实际创建一个健康 Worker，读回其独立卷和已验证地址，重复请求复用原容器，冲突分配被拒。WSL 路径映射须校验同一 inode；只允许匹配本发行版的 Docker Desktop 额外标签。测试资源已清理。不等于 DE-Server 动态部署验收。

仍未验证：独立客户机、实装 systemd 与整机重启、正式证书签发、持续负载和发布。不得以当前测试代替正式验收。
