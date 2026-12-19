# Linux amd64 · DE-Node 本机安装

## N4 原生安装器（内部验证）

仓库 `de-node/` 下 `CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -o ../dist/node20/node-install ./cmd/node-install`。独立核验安装器与 SHA256SUMS 摘要；不要在目标机直接信任随包提供的摘要。仅支持单一 PEM CA、受信固定单元模板及 Linux amd64 静态程序。预先创建当前用户拥有、权限 0700 的空白绝对目录作为 STAGE。

```sh
./node-install --bundle "$BUNDLE" --manifest-sha256 "$DIGEST" --root "$STAGE" --dry-run
./node-install --bundle "$BUNDLE" --manifest-sha256 "$DIGEST" --root "$STAGE"
```

以上仅暂存，不自动启动。`--live` 会修改系统服务，需授权与独立主机验收。`qa/validation/node20/package_live.py --native` 为非特权真实注册验证。管理端安装队列现在调用原生 SSH 接收路径，不要求目标机有 Python。管理端自身的打包工具仍依赖 Python。

### 受控 SSH 的本地前置

操作员先通过独立可信途径核验并部署 `node-install`，限定两个固定入口：`/usr/local/libexec/weyai-node-stage` 对应非特权 `node-install --receive-stage`，`/usr/local/libexec/weyai-node-install` 对应经本地审批的 `node-install --receive-install --live`。两个命令均通过 stdin 收包或摘要，不接受网页指定的命令、参数或目录。不得为普通 SSH 用户授予任意 root 命令权限。未授权时不执行系统安装。暂存验收两个入口均改用 `--root` 指定同一个私有测试目录，禁止与 `--live` 混用。

系统安装要求 `/etc/weyai-node-install.json` 为 root 所有、0600 的独立策略，键 `inboxUser`（非 root 身份）、`agentSha256`（预先批准的二进制）、`caSha256`（单证书 DER）、`server`（固定 HTTPS Origin）。已有服务身份和信任根不自动替换。原 Python 接收器作为兼容参考保留。

## N3 Python 参考安装器

只部署 [上报服务](../de-node.service)，不传 `-policy`、不开放任务执行，不使用 SSH、Docker、包管理器或网络下载。安装器不运行候选程序做预检。真实启动后由服务访问指定 HTTPS 管理端。注册、吊销及心跳核对见 [NODE.md](../NODE.md)。

## 信任和输入

使用可信发布渠道提供的 `linux/install.py` 和其上一级的 `de-node.service`（保留相对位置，受管理员保护），Linux x86_64、Python 3.9+ 标准库。由可信打包方在私有目录预置：

- `de-node`：经批准的 Linux amd64 上报程序。ELF 头检查不替代对发布来源的核验。
- `de-node.service`：与安装器旁的上级模板逐字节一致。
- `ca.pem`：受信任的 PEM 证书，不含私钥。`server.env`：单行 `DE_NODE_SERVER=https://node.example.org:8443`，只支持 DNS 名或 IPv4，不带路径、登录信息或查询参数。
- 首装 `enroll.json`：管理员下载的专用短期邀请，含 tenantId、nodeId、token。操作员所有，0600，不用链接、不贴日志。已注册升级时不要提供邀请，也不要把它列入升级清单。

打包方在该目录制作清单（LF、两个空格、固定文件名），通过**独立可信渠道**交付清单 SHA-256。不要在目标机上对未验证的包现算摘要充当信任锚。

```sh
sha256sum de-node de-node.service ca.pem server.env enroll.json >SHA256SUMS
# 已注册升级改用：sha256sum de-node de-node.service ca.pem server.env >SHA256SUMS
sha256sum SHA256SUMS
```

## 隔离预检与安装

从仓库根运行，`BUNDLE` 指向私有预置目录，`DIGEST` 为独立收到的 64 位小写十六进制摘要。使用普通用户和空的专用绝对路径（0700），不用主机目录、挂载或链接。暂存会复制真实邀请，验证请用合成凭据。

```sh
stage=$(mktemp -d /tmp/de-node-stage.XXXXXXXX)
python3 -IB deploy/enterprise20/linux/install.py --root "$stage" --bundle "$BUNDLE" --manifest-sha256 "$DIGEST" --dry-run
python3 -IB deploy/enterprise20/linux/install.py --root "$stage" --bundle "$BUNDLE" --manifest-sha256 "$DIGEST"
```

`--root` 不调用 systemd、不切换身份、不启动节点。`--dry-run` 不落盘。离线回归：`bash qa/validation/node20/install_linux_test.sh`，默认用 `/bin/true` 模拟 ELF，可指定 `NODE_TEST_BINARY=dist/node20/de-node`。测试只在临时目录写入，模拟服务失败，不代表真实注册或 systemd 验收。

## 经单独授权的本机运维（本阶段未实装）

仅在批准的独立节点，由本机管理员以 root 操作，提前准备专用非登录用户和同名主组 `de-node`（非零 UID/GID、无附加组）。要求 systemd、可信系统目录、无额外 unit 覆盖或同名其他服务。检查备份和磁盘空间，确认目标，禁止并发修改。将上述两条 Python 命令中的 `--root "$stage"` 替换为 `--live`，先预检再实施。不会创建账户。首次启动前确认邀请未过期。

安装至 `/usr/local/bin/de-node`、`/etc/de-node/{server.env,ca.pem}`、`/etc/systemd/system/de-node.service`。`/var/lib/de-node` 为服务用户 0700，邀请 0600；已有身份或待用邀请不覆盖。注册后由节点删除运行目录内的邀请，操作员须另行安全处理源副本。注册后用无邀请升级包重复运行。拒绝原地更换 CA 或管理端；失效邀请、迁移、状态损坏需人工核查，勿清空状态重试。

变更后重启，未变更则确保启动。3 秒后检查 `is-active`，不是业务健康证明。升级激活失败时恢复被替换的二进制和已有 unit，再尝试启动旧版；首装无旧版时尝试停止并移除新二进制，保留配置、unit 和所有状态。失败后核查 `systemctl status de-node`、启用状态和管理端心跳。回滚不覆盖断电、进程被强杀、后续掉线或业务失败；必要时以可信旧包重新部署，不删除身份和序号。
