# N6 · Linux 双机候选只读预检

适用 Linux amd64，当前验证 N5 候选 DE-Server 2.0.0-beta.3、Worker `sha256:d3d01196e9120a9b7a0be5625b6d444506178cbea31e8ba1bb0136509fe9cf02`。没有安装、启动、拉取、上传、SSH 或写系统配置的行为。程序只访问本机 Docker Unix socket 和明确指定的管理端 `/health`。不需要 Python、Go 或登录凭据。先通过可信渠道核对二进制 SHA256：`9bc098681383fca5a903bfe328ea1e557f8dfbc69259ef63e015a258f5b81cb2`。仅在授权测试机使用已有 Docker 访问权限执行，不要额外授予 Docker 权限。

在两台目标主机上分别运行，替换已有的 HTTPS 地址、CA 文件和内部 bridge 名称。保存输出为各自的 node-a.json / node-b.json：

```sh
chmod u+x ./node-check
./node-check -server https://de.example.invalid -ca /etc/de-node/ca.pem -network de-workers > node-a.json
```

两份报告放在同一台 Linux 主机后执行：

```sh
./node-check -pair node-a.json node-b.json
```

退出 0：本次检查通过；1：条件不满足，查看 JSON；2：参数错误。`Native` 排除 WSL 与 Docker Desktop；`Runtime` 检查 Docker API v1.44；`Image` 为空表示候选镜像缺失或不匹配；`Network` 要求本地 internal bridge；`TLS` 要求 CA 与域名验证及服务、版本匹配；`System` 仅检查 PID 1；`Account` 检查本地 de-node 非 root 用户及组；`Capacity` 粗检 /var/lib 与空闲内存。`-pair` 同时检查两个报告均合格、本机标识与引擎标识不重复、管理地址及 CA 一致。报告含标识摘要，按内部资产信息保管。

不校验报告真实性、时效、物理主机归属、Worker 出站链路、systemd 实装、模型授权或跨机迁移。即使通过也不是部署授权或正式验收。当前包未签发，仅用于隔离验收。
