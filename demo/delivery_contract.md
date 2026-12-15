# D1 Demo 安装合同

- 管理端（同一个已完成 A02 隔离准备的 PID 1）在「保存」时调用 `delivery.review(owner, im)` 只读生成 `{'release': sha256, 'content': {...}}`，然后在独立的「批准」操作调用 `delivery.approve(owner, im, seen)`；`seen` 是保存/展示过的 `review()['release']`。只有管理页自身的审批数据库不会自动使 D1 发布获批。`delivery.install(owner, im)` 只在获批且内容未变时派发，返回 `(slot: Path, release: str, facts: dict)`。可信管理端负责鉴别实际 UI 操作者；这三个函数不是对用户暴露的网络端点。所有写仅在私有 tmpfs。
- `slot` 固定 `/opt/weyai-de/demo-seat`；原 base 经 A02 的 pinned loopback OpenSSH 独立批准/回读，保持原包与旧 owner 不变。Demo 选中的 owner 与其 `im.rooms[owner]` 是新发布的配置；仅 `A-backup` / `A-peer` 可选。Demo 发布的 `release` 不等于 `base_release`。后者仍是 DSH/原 frozen app image `w.STORE/'current'` 的版本，需要原安装快照时使用 `facts['base_release']`。
- `slot/employee.py` 来自 `demo/employee.py`（暂定只一个文件）、`slot/weekly` 是实际验签安装的五个成熟周报模块及配套 manifest、`slot/data` 是两份固定合成 CSV、`slot/deployment` 是 `seat.json` / `grants.json` / `binding.json`，以及 `release.json`（审批对象）和 `receipt.json`（目标安装回读预期）。审批摘要包含 employee/周报模块/两份 CSV 的各自 SHA-256。
- 挂载原固定 runtime snapshot 到 `/opt/weyai-de/running`、`slot/weekly` 到 `/opt/weyai-de/weekly`、`slot/data` 到 `/de-data`、`slot/deployment` 到 `/de-deployment`，并只读挂载已固定摘要的 `slot/employee.py`。`seat.json` 不增加老引擎所用字段之外的键：`review` 为 Demo 发布，`base_release` 为原 base，`owner` 与 `room` 为新配置。`binding.session_id` 按新负责人的房间计算；周报工具授权的是负责人房间的工具 session，不是给普通提问人的原始数据访问权。
- 可选的启动前回读入口 `delivery.check(slot, release)`；安装回执 `im_online=null`，员工在线必须由实际负责运行员工生命周期的一侧基于自身就绪回执独立证明。审批、安装与员工设备密钥分离。

验收：未批准、其他 owner、审批后源变化、旧安装和伪目标均不能派发；真实安装按同一摘要回读。隔离回归只跑 D1，不执行外部模型、不触碰宿主服务。
