# A-02：固定 Linux DSH 技术候选安装入口

`install.py install <candidate.zip> <trusted-ed25519.der> <local-seat.json> <empty-private-seat>`。只限本机受限 Linux 容器；不要在客户机运行。公钥和登记从本地受信登记路径供给，不能取自 ZIP。签名的是规范 JSON 的实际字节；在复制前校验租户、员工、主机（包括当前容器 hostname）、实例、IM 登记以及第 2 版 T05 合成配置审批摘要。此登记不是物理主机或 IM 身份认证；本工具不消费上一条生命周期的租约，也不是客户服务启动器。

ZIP 只有 `manifest.json`、`manifest.sig` 和三件固定的未压缩普通文件。只按代码里的固定目的路径独占创建，逐字节核 SHA-256；不从包里取安装命令、路径、根钥、脚本或 URL，不用通用解包。临时目录完成后一次改名为 `active`；失败不启用。要求槽为空、父目录由本轮唯一安装者控制，不支持并发更新旧安装。`install.py verify <trusted-ed25519.der> <local-seat.json> <seat>` 在只读安装树上重新验签、查登记、逐项重算摘要；篡改应拒绝。两命令成功退出 0，拒绝退出 2。

**当前状态：固定运行时包的正反例已实测。** [同一 ZIP 的签发、安装、两轮冷启动与负例](../../qa/evidence/verify13-bundle-20261208T145408Z-2b6a14/README.md)。此前缺失的三件固定载荷已在 D 盘核验；SDK 从安装目录实际启动。保留[早期 11 个测试负例](../../qa/evidence/verify13-bundle-20261208T110027Z-d67ecf/negative.stdout)。这是运行时测试包，不含交付态员工服务、IM 身份回读或模型问答。

## 操作入口（项目根）

- `python -I -B qa/validation/runtime-bundle/negatives.py`：全新本机断网容器验证拒绝，返回真实容器退出码。
- `python -I -B qa/validation/runtime-bundle/run.py`：仅从回执 `missing` 中的固定 D 盘路径取字节，不以联网或全盘搜索替补。源布局对应 `qa/spikes/weekly-tool-dsh/host.py:20–26` 和 `qa/spikes/linux-runtime/offline_probe.py:6–8`。固定输入齐备后，依次尝试用临时 Ed25519 私钥制包、将同一 ZIP 送入只收包和登记的新容器安装、再在另一新容器只读回验文件与 SDK 响应；任一步失败不算通过。私钥仅在制包容器 tmpfs，根公钥经本机签发输出单独登记，不随 ZIP 分发。
- `python -I -B qa/validation/runtime-bundle/run.py --replay qa/evidence/<已有本机候选回执目录>`：用其 `artifact/candidate.zip` 和单独受信提供的 `registration/` 做冷验，不再签发。仅供本机夹具；不信任第三方提供的包与附带公钥。

三个输入 SHA-256（必须与清单及实际文件均匹配）：

|固定文件|SHA-256|
|---|---|
|`deepseek-harness-sdk-runtime-linux-x64`|`ad35d8d764002adb6812cfb5e97aa55abf887ada0ea7ca9156ff1cbb2d1ed7a8`|
|`linux-x64-gnu-napi-v9.node`|`23048ee9bb5ee3bc20bce334b2fc7d3b5ad9c6b17028d0d40c2c54e199f0b826`|
|`system.node`|`dfa6d5861f51ddb5112a7c92e560752d79c2a89362c0634c8d4f0fc888b21487`|

没有修改生命周期、群聊、私聊或上游文件。无远程部署、真实模型推理、生产凭据、客户授权、许可/SBOM 签核或 IM 同轮往返证明。
