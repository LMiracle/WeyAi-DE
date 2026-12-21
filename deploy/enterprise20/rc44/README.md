# RC.4.4 服务器总览和受控接入

入口：登录 `/admin/` 后打开 `/admin/servers`。平台管理员可跨企业查看节点签名心跳、主机指标、员工业务状态与匹配的容器健康状态。未上报和离线不能视为健康。旧节点兼容原报告；主机名、操作系统及管理 IP 由安装时宿主机提供，与容器名分列。

## 受控接入

1. 用 Linux amd64 编译 `de-node` 与 `de-server/bootstrap`，后者只读挂至控制容器 `/opt/de-node/de-bootstrap`。在目标使用相同镜像存储驱动的可信发布机运行 `python3 deploy/enterprise20/rc44/release.py --help`；生成独立发布目录，向控制机只读挂载 `/opt/de-node/release44`。只提供 control/ca 与 edge/ca 公共证书，绝不打包私钥。Worker 摘要必须与 DE_NODE_IMAGE 一致。
2. `CONTROL_IP` 为控制机内部 IPv4。设置 `DE_DEPLOY44=1`，`DE_SSH_ALLOW` 仅填经过批准的 `IP:端口` 列表，半角逗号分隔；留空拒绝远程操作。控制机 /node/ 与 runtime 网关只允许明确的目标回连地址，分别核对 9443、8443 和握手证书。不要开放 Docker API 或全网放行。目标必须为未安装节点的 Ubuntu 24.04 amd64、Python 3、root 或免密 sudo，磁盘至少 8 GiB 可用。
3. 从可信控制台取得 SSH 主机公钥指纹；按一次操作输入密码或私钥和可选口令。只读测试和部署是独立操作。部署预检通过后，补装缺少的 Docker Engine 和 Compose，不升级已有包。节点、relay、运行镜像和策略按固定清单部署。SSH 不接收用户命令。关闭或重启导致结果不明时先核实原机状态，禁止重复下发或清空数据。
4. 等待连续签名心跳和就绪检查通过，再在资源池授权企业。页面持久化非敏感连接配置与操作结果，不保存 SSH 密码、密钥或口令。旧节点管理地址未登记时显示未登记。

## 验证范围

`de-server/tenant` 下运行 `python3 -B -m unittest test_servers44` 和 `python3 -B qa_servers44.py`。`qa/validation/node20/deploy.py --monitor44` 验证实际 Docker 节点和员工健康回读。`de-server/bootstrap` 在 Linux 运行 `go test -run TestManaged44 -v`。独立空白第三台机器的自动补装、激活及首次入职仍待实机验证；不要覆盖已有生产节点做此测试。
