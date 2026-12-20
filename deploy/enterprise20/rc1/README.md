# WeyAi-DE 2.0.0-rc.1 · 内部离线验证包

本包用于新建隔离环境，不覆盖既有部署。Linux x86_64 需要 Docker Engine、Compose v2+、Bash、OpenSSL、coreutils、awk 和 unzip。无需在宿主机安装 Python。四份镜像归档启动五个容器：DE-Server、DE-IM、成员网关（含 Web）、两个独立员工 Worker。Linux 节点工具随包附带，不自动部署。不是正式签发版本。

## 首次安装

先从独立可信渠道取得 ZIP 的 SHA256；核对后解压至新目录，不要使用旧包目录。示例：

```bash
sha256sum WeyAi-DE-2.0.0-rc.1-qa.zip
unzip WeyAi-DE-2.0.0-rc.1-qa.zip -d weyai-rc1
cd weyai-rc1
bash stack.sh check
bash stack.sh load
bash stack.sh init
bash stack.sh up
bash stack.sh admin
bash stack.sh status
```

首次执行 admin 时在终端私下设置管理员密码。管理入口 `http://127.0.0.1:19771/`，成员入口 `http://127.0.0.1:19772/`。只绑定宿主回环。端口冲突时，在 init 前设置 `DE_SERVER_PORT` 和 `DE_MEMBER_PORT`。如指定 `DE_PROJECT`，须为 derc1 开头、后接 2–24 位小写字母或数字，后续命令保持一致。停止用 `bash stack.sh stop`，恢复用 `bash stack.sh up`，不要重新 init。保管 `$HOME/.local/state/weyai-de/$DE_PROJECT/credentials`（默认项目 derc1local）及所有数据卷和 wrap 卷，勿上传凭据。旧环境升级、数据导入需另行备份与验证。

## 边界

- 离线指交付介质和镜像加载，不含模型权重和外部身份服务。默认模型为 qwen2.5:1.5b，需另备可达的本地模型服务。管理员先创建企业、部门、成员，绑定身份后再让员工入职。
- `windows/` 内是未签名 Windows x64 候选安装程序，需要独立下发的受信 QA 企业配置及可达 HTTPS 服务，不能直接用上述 HTTP 地址。没有随包提供私钥、客户配置、AI 密钥或模拟登录服务。真实 MaaS 登录和计费未验。
- `bin/` 为附带的 Linux 工具。node-check 为只读预检，de-node-life25 为节点程序；node-install、de-bootstrap、runtime-edge 不在默认启动链。不得在未授权的主机执行安装、启动服务或配置 Docker 权限。
- 此版本沿用组件内部版本号。校验清单用于发现损坏，不代替发布签名或异机验收。
