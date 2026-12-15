# 群员工接入边界

**结果通知（显式试点）**：[业务与投递分账、批准与丢回执查证](../../qa/validation/tenant-result-reply/README.md)。不能用业务完成回执替代 IM 送达，也不能从历史收件自动发言。

**销售跟进结果核对**：`reconcile` 只读业务库，精确匹配后补记本地完成；`status` 和 `execute` 保持独立。[试点范围与证据](../../qa/validation/tenant-effect-reconcile/README.md)。

**显式销售跟进登记（试点）**：[执行前占位、正常回读与崩溃停在未知](../../qa/validation/tenant-history-effect/README.md)。收件票据本身不能执行业务。

**持久历史收件（显式试点）**：`receive-installed-history.mjs` 在同一事务中确认受信本地收件并推进位置；[命令、兼容限制与两次故障验收](../../qa/validation/tenant-history-inbox/README.md)。可重新读取不等于可重执行业务。

**只读恢复（显式试点）**：[群尾建位置、按当前身份逐条续读](../../qa/validation/tenant-group-resume/README.md)。旧位置不是授权；下游确认与常驻重连另验。

**显式提交（不影响默认只读）**：`submit-route-candidate.mjs` 只接受受信宿主对一个原问及确切正文的单次授权；提交使用原消息/成员版本，超时不重发。[三端试点及限制](../../qa/validation/tenant-conditional-commit/README.md)。

**只读候选复核**：`observe-route-candidates.mjs` 仅向本地受信消费者提供候选记录及同一原件的只读复核。失效不能复活，读时一致不授权写入。[接口及真实场次](../../qa/validation/tenant-candidate-recheck/README.md)。

**双员工只读分工**：`observe-installed-events.mjs --clause-indices` 可附带原消息的分句位置，默认仍只记录动作，不输出正文、不执行任务。两个签名席位在同一群、同一原问上的分工见[实测及证据](../../qa/validation/tenant-route-dual/README.md)。

**真实群事件的只读观察**：`observe-installed-events.mjs` 从当前群尾序号读取新行，使用受信席位的已签群路由，仅记录原消息 ID、序号及判断，不调用群回复或工具。[新场次实测](../../qa/validation/tenant-route-observe/README.md)。

**安装槽中的签名群路由**：`installed-routing.mjs` 使用目标端固定的只读验签入口，匹配原部署和当前独立批准后才调用路由判断。[发布和验收说明](../../qa/validation/tenant-route-release/README.md)。

**冻结的租户群配置**：`frozen-routing.mjs` 在独立提供的部署范围与摘要匹配后才把配置交给 `groupDecision`，不发群消息。未指定联络人时所有歧义均让位。[生产端合同及跨层验证](../../qa/validation/tenant-routing-freeze/README.md)。

**租户席位只读单群核对**：`tenant_membership.py` 读取已签安装槽，配合 DE-IM 专用运行身份接口。不进入群消息循环，不授予发言权。[接口、实机结果与边界](../../qa/validation/tenant-group-membership/README.md)。

`groupDecision({employeeId, config, room, event})` 返回 `work`（只含本人的指派片段）、`clarify`（只允许配置的一个在群联络人发固定澄清，不调业务工具）或 `yield`。配置提供企业、群、稳定员工 ID 和岗位别名；`room.members` 与 `event` 须来自当前员工认证后的 IM 读取，作者类型以当前成员信息为准。已撤/未知身份不由静态配置补回。没有发送、模型或文件权限藏在这个纯函数里。

这是一段可接入的保守中文群指向语法：句首 `@稳定ID`、句首岗位＋请求动作、分号/换行分配独立职责；其他语法不猜。它不是通用语义模型，无法保证解析所有自然表达，也不负责重放去重、跨进程联络人选举或客户端身份认证。

`checkDraft(before, now)` 仅能否决草稿。根、游标、任一依据版本、员工/群或当前成员状态不一致即 `yield`；一致也只返回 `conditional-only`，**不表示普通发送安全**。必须由 IM 在同一数据库事务中重新鉴权、核版本并插入；没有这样的正式接缝就不要发布受此约束的群稿。现阶段的组装与普通投递只在 `qa/validation/groups/`，没有改写 DE-IM，也没有接入发布候选。
