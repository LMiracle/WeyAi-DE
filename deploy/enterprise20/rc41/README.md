# WeyAi-DE 双机部署 RC4.1

以 RC.4 离线镜像摘要为准。控制机 `control.yaml` 与执行机 `node.yaml` 分别部署为 `/data/weyai-de/compose.yaml`。二者各自的 .env 仅留本机，禁止复制整个目录。控制机将 admin16.html 只读挂到 /enterprise；后台在 /admin/ 下请求 /admin/api/，不与成员 API 混用。执行机 worker 网络保持 internal，relay 只转发 edge 和两个获准 HTTPS 域名的加密流，不解密业务内容。仅节点代理可访问 Docker socket。

- 查看状态：在两机分别 `sudo docker compose -f /data/weyai-de/compose.yaml ps`。管理端 `sudo nginx -t`。控制机 loopback 19443 使用站内自签证书，公网域名未签发前不得用跳过校验代替正式 TLS。
- 首次管理员凭据：仅由管理员在控制机受信终端领取 `/data/weyai-de/admin.initial`，登录后更换。改密后 `verify.py` 不再适用。禁止再次初始化或重置密码来通过测试。
- 重要资产：控制机 server、im 卷和 control、wrap；执行机 state、derc41live_nodewrap、员工卷及快照密钥。停写并取得授权后做异机备份。节点受单企业约束，初始企业 WeyAi；新增企业需另注册节点。
- 回退：先暂停实际员工并核对回执；只停止本项目服务，保留所有卷与身份。不要运行 down -v。移除入口前确认只回退本项目 Nginx 片段并先 nginx -t。恢复时先控制机再执行机；不得手工并行启动旧员工。
- 若使用 Docker 29 的 containerd 后端，装载时记录本机 OCI manifest ID。对照 `rc4/images.json` 的配置摘要，用 `ctr -n moby content get` 验证 manifest.config.digest；`resolve_images.py` 需要在保留 rc4/rc41 相对结构的源码树中执行。两个执行端配置中的员工 ID 以执行机已校验 manifest 为准。控制机还需挂载 `de-server/tenant/{admin16.html,provision16.py}`，开启 DE_REMOTE_ONLY 后不再列出未部署的本地模型。
- relay 只允许 api.weytoken.com 和 kb.weytoken.com；执行机 .env 中的 API_IP、KB_IP 应由宿主机解析并核对为公网 IP，不能由中继通过同名 Docker 网络别名解析自身。上游地址变化时，核实新解析及证书，再仅更新 relay 并从员工网络验证 `/v1/models` 与 `/agent/v1/me` 匿名均为 401。
- 公网启用前验证 DNS、证书、外部回调白名单、管理端访问策略。只公开 / 与 /admin/，禁止代理 /node/ 到公网。443 仅限可信证书，保持 9443/8443 仅私网执行机可用。
