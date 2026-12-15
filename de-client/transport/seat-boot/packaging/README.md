# 单席位开机组件归档（pilot1）

交付文件：`de-client/dist/pilot1/weyai-de-seat-boot_0.1.0-pilot1.zip`  
SHA-256：`4c2964c50d56d9d5e981a151961be4fb6f3bbf29bd2d6cbaa22519d2f5f38247`

本 ZIP 是未签名的独立组件归档，不替换、修改或重签既有 ZIP 和 `.deb`。它仅包含以下五个根级文件，顺序固定：

1. `prepare.py`
2. `weyai-de-seat-network.service`
3. `worker.conf`
4. `socket.conf`
5. `link.conf`

每个文件按原始字节收录；构建器固定校验[终版冷启动实证](../../../../qa/evidence/verify13-seatboot-b08b745f014eed60) `events.jsonl` 中 `installed.data.modules` 的 SHA-256。归档使用普通 `ZIP_STORED`，时间统一为 `1980-01-01 00:00:00`，属性统一为 Unix 常规文件 `0644`；无目录项、链接、额外字段、注释、元数据文件、安装钩子或凭据。它不会执行归档内的程序，不会安装或启用服务。本归档的验证不证明能下发到客户主机或在该主机冷启动；适用条件见[组件说明](../README.md)。

## 构建与验证

从项目根目录执行，构建仅依赖 Python 3 标准库。参数为**已存在**的输出目录。若同名输出已存在，构建退出 `1` 且不覆盖；复现时可指定另一个已存在的空目录，无须删除已交付文件。

```text
python -IB de-client/transport/seat-boot/packaging/build.py de-client/dist/pilot1
python -IB qa/validation/seat-boot-delivery/test_archive.py -v
```

测试读取交付 ZIP，独立核对归档结构、源件字节与终版实证，并在两个新进程中各构建一次（均只保存在内存中），与交付文件逐字节比较。测试还检查源件变化、链接及同名输出的拒绝行为。构建和测试均不访问网络、不执行组件、不读取运行凭据。
