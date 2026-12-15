# WeyAi-DE Linux 宿主包｜Ubuntu 24.04 amd64 试点

**本包安装员工运行所需的宿主，不是员工本人，也不是部署授权。** 它只携带常驻入口、systemd 单元、系统账号声明、已安装文件的只读发布工具和本说明。不包含 DSH、租户数据、设备凭据、签发私钥或 SSH 配置，不会自行启用服务、配对、向外联网或修改历史两个 ZIP。只针对当前冻结运行时和单席位布局。

管理员先从独立受信渠道核对宿主包的发行 SHA-256 与来源，再按目标机变更流程安装 `.deb`。同目录的校验和仅用于查错，不能代替签名仓库或独立信任来源。未经客户批准不要在生产机安装。缺少 Python 3.11+、systemd 252+、OpenSSL 3 或 util-linux 时不强制跳过依赖。

## 安装与首次开通分开

1. 通过 Debian 包管理器安装宿主包。安装创建无登录账号 `weyai-de-worker` 及观察组 `weyai-de-observe`；首次安装遇到同名已有身份默认停止，不接管已有账号。包不接触员工私有状态，不给部署者 sudo；仅经运维批准的只读观察账号才能加入观察组。工作账号不能有其他特权组。
2. DE-Server 按正常审批经受限 SSH 安装到已登记席位，状态为 `installed_verified` 后，由**独立可信的管理流程**提供 `/etc/weyai-de/approval.json`（root 所有、不可被组或他人写）。只包含 `release`（管理端复核的整包摘要）、`binding`（该 SSH 登记身份）、`target`（完整企业/员工/主机/实例/IM 目标）。不要从待发布目录自行计算摘要后当作批准。两个独立登记的公钥位于 `/opt/weyai-de/trusted/{runtime,employee}.der`。
3. 本机管理员运行 `python3 -I -B /usr/libexec/weyai-de-host/publish.py prepare`。从固定席位 `/var/lib/weyai-de/seat/current` 仅读指定文件；验证摘要、目标及两份签名后，在 root 保护的 `/var/lib/weyai-de-host/current` 原子发布独立副本。绝不运行接收目录中的代码或修改原件。`verify` 只读检查；同版本 `prepare` 只验证，不重新复制。已有快照与批准不符时拒绝覆盖；该版本不负责升级、换绑、删除或回滚。不要手工合并目录。
4. 正式启用前，单独提供 root 保管、权限 `0600` 的 `/etc/weyai-de/employee.boot.jsonl`。单行 JSON 字段为 `release`、`computer`、`device_token`、`im_base`、`model_base`，其中 `release` 必须与批准相同。不要打印文件、通过聊天传密钥、或将其放入 `.deb`。由可信连接服务在每次启动时重建 `/run/netns/weyai-de`，提供该隔离网络内已认证的回环 IM/模型通道；本包不创建通道。上线环境应另配服务依赖顺序，不能只依靠 `network.target`。无通道不应启用。
5. 运维确认范围后，显式由系统服务管理器加载并启用 `weyai-de-worker.service`。不要以 `enable` 返回成功作为上线。systemd 启动时会将已发布快照只读挂到 `/opt/weyai-de/running`，保留独立状态目录；PEM、SSH 私钥或真人令牌都不应提供给员工。验收要看管理端 `presence`、IM 本人私聊、系统服务自动恢复以及试验机重启后原设备再次上线。

生产签名仓库、凭据交付和跨机连接服务不属于此试点包。卸载、清除数据、账号退役和已有服务切换是独立变更，不要用重装或手工清空目录来代替。
