# WeyAi-DE 2.0.0-rc.2 QA · 单机 Linux amd64 离线部署

本次更新启动器和拓扑，沿用 RC.1 镜像及未签名 Windows RC.1 客户端。只用于独立测试项目，禁止覆盖旧环境。先核对来自包外的 ZIP SHA256，再解压至 Linux 本地可执行文件系统。需要 Docker Engine、Compose v2+、Bash、OpenSSL、coreutils、awk。宿主无需 Python。不要执行来源不可信的脚本。

```bash
bash stack.sh check
bash stack.sh load
bash stack.sh init fixed
bash stack.sh up
bash stack.sh admin
bash stack.sh status
```

init 仅一次，选择 fixed（默认，两个固定席位）、dynamic（不创建固定席位）或 mixed（两个固定席位与动态节点）。切换模式需要新项目，不改旧项目。默认项目 derc2local；可事先 export DE_PROJECT=derc2demo01 并在所有命令保持一致。初始化前可指定 DE_SERVER_PORT、DE_MEMBER_PORT，默认 19771/19772。仅监听本机。凭据、模式、证书在 $HOME/.local/state/weyai-de/项目名 下，保留该目录、全部卷及解压目录。不要把 credentials 当脚本执行。

固定模式管理端 http://127.0.0.1:19771/ 。动态或混合模式使用 https://127.0.0.1:19771/ ，由本机初始化临时证书（30 天），先独立核验 control/ca，禁止关闭证书校验。成员入口 http://127.0.0.1:19772/ 。管理员首次设置密码后登录、创建企业、添加成员。动态或混合模式在管理页面为该企业创建节点邀请，保存到私有文件，再执行：

```bash
bash stack.sh enroll < /受信路径/邀请.json
bash stack.sh status
```

仅在批准访问 Docker 的专用主机上使用 enroll：它向受信节点代理授予本机 Docker socket 权限，等同主机管理权限。一个项目仅绑定一个节点。节点启动不代表注册成功，须在后台看到在线及签名心跳后再选择节点。邀请失效时不要清空身份重试。运行时边缘服务与节点通过内网通信。stop 不删除数据；先停止节点任务领取，再按容器 ID 和原卷核验后保存运行清单，逐个停止动态员工，最后停基础服务。维护前请先让在途业务结束，避免执行结果不确定。`bash stack.sh up` 先恢复基础服务，再按清单启动原容器和节点；暂停和撤权状态不会自动解除，离职或已停机容器不在清单内。停启期间请勿同时在管理端操作。脚本需要 flock。

离线指镜像及安装介质。包不含生产签名、真实 MaaS 账号、企业配置签名私钥、模型、模拟登录或测试模型。模型预设 qwen2.5:1.5b，动态员工须另备受信内部网络模型服务 host.docker.internal:11434。正式域名、外部模型和真实身份需另行配置与验收。动态节点工具仅限本机验证，未授权异机安装。
