# Docker lab 员工容器

`worker` 使用冻结宿主包的原版 `resident.py` 和批准 release 内的员工代码、DSH 及 NARB 原生插件；模型容器只是无凭据、本地 OpenAI SSE 对端，不执行员工逻辑。Docker Desktop 上 relay 是 `network_mode: none` 的命名空间提供者；worker 加入它，因此两个进程都只见 `lo`，且看到 `A-test-linux`。不映射宿主端口。

## 启动与回读

在 `WeyAi-DE` 根目录的 Git Bash 中运行：

```bash
# 同一 Docker Desktop 若已有 weyai-de-lab-r1-worker:local 镜像，可省略构建。
python3 -IB deploy/docker-lab/worker/build_image.py
lab_worker() { docker --context desktop-linux compose --env-file deploy/docker-lab/worker/compose.env.empty -f deploy/docker-lab/worker/compose.yml "$@"; }
lab_worker config --quiet
lab_worker up -d --pull never --wait --wait-timeout 60 worker
lab_worker ps worker relay
lab_worker exec -T --user 65534:65534 worker /usr/bin/python3 -IB /opt/wey-lab/health.py status
worker_id=$(lab_worker ps -q worker)
docker --context desktop-linux logs "$worker_id"
```

前置条件：`weyai-de-lab-r1-release` 已由发布端部署 `current`；`weyai-de-lab-r1-imwire` 的 `im.sock` 可由 UID 65534 连接；`weyai-de-lab-r1-boot` 含 `root:root`、`0600` 的 `boot.json`。引导字段是 `release`、`computer`、`device_token`、`im_base`（`http://127.0.0.1:18443`）、`model_base`（`http://127.0.0.1:18444/v1`）。只由父级写入引导。启动器读取一次，关源文件，以匿名 stdin 管道降权 `exec`，resident 自己关闭 stdin；DSH 不可读引导文件，且 worker 不挂 IM wire 卷。`/usr/bin/python3` 是 3.12；运行 resident 和 DSH 的 UID/GID 都是 65534。健康检查以该身份查询原版 `employee.sock`，仅 IM 权威回查为真才健康。只查询 `http://127.0.0.1:18444/audit` 可读模型 `requests`/`accepted`/`rejected` 计数，不消耗推理。

```bash
docker --context desktop-linux restart "$worker_id"
lab_worker up -d --no-deps --pull never --wait --wait-timeout 60 worker
lab_worker exec -T --user 65534:65534 worker /usr/bin/python3 -IB /opt/wey-lab/health.py status
lab_worker exec -T relay /usr/bin/python3 -IB -c 'import http.client; c=http.client.HTTPConnection("127.0.0.1",18444,timeout=3); c.request("GET","/audit"); r=c.getresponse(); assert r.status==200; print(r.read().decode())'
```

重启只动 `worker`。`/run/weyai-de` 是每次启动重新挂载的 tmpfs，SQLite 账本在 `weyai-de-lab-r1_worker-state`，配对/批准 release 不重做。保留项目父侧的其他服务和持久卷；不要用 `down -v` 或 `--remove-orphans`。同时重建 relay 时用 Compose 一并重建 worker，以便绑定新容器的网络命名空间。

## 隔离冒烟

```bash
python3 -B -m unittest discover -s deploy/docker-lab/worker -p test_contract.py
python3 -IB deploy/docker-lab/worker/smoke.py
```

冒烟创建独占临时 Compose 项目，产品原安装器验证两份已归档签名 ZIP 后，实际只读挂载 release 子路径。真实 DSH 走本地模型完成两次有界推理；另测透传 SSE、boot 路径拒绝和原版 resident 在拒绝连接的合成 UDS 对端前正常启动、Docker restart 后仍到达同一拒绝点。它不挂真实项目卷，不提交业务私聊，不验证真实 Cumora 的配对、`posted`、引文或重启恢复业务。镜像通过 WSL 内的允许清单离线收集 Ubuntu glibc 2.39、Python 3.12、OpenSSL 和 util-linux；不会导出 WSL 或读取项目 `.env`。
