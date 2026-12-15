# Windows live-provider 合同

仅 Windows 父级验收可发真实请求；本模块没有 CLI、没有本地 HTTP 服务，导入或构造对象不会读取凭据或发请求。

```python
from demo.live_provider import Provider, ProviderError
provider = Provider(project_root, persistent_ledger_path)  # 两个参数均为 pathlib.Path
assert provider.approve_text(text)  # 精确匹配内置合成题库，不授予 IM 或读表权限
result = provider.complete({
    "model": "deployment-chat",
    "messages": [{"role": "user", "content": text}],
})
choice = result["choices"][0]
```

- 示例常量 `HELLO_TEXT`、`TOTAL_TEXT`、`REGION_TEXT`：`你好，销售同事，这是一条合成测试。请用一句话介绍你能做什么。`、`请根据演示数据汇总本周销售，按退款日扣除。`、`请根据演示数据按区域汇总本周销售，按退款日扣除。`。父级先完成本地授权、收件人选择和去重，并投影为仅当前合成问句。可带一个位于最前的 `system`/`developer` 文本 persona（校验形状后丢弃，出站用 Provider 固定指令）；不要传历史、额外提醒或 IM/DSH 元数据。
- 返回只含 `{"choices":[{"message":{"role":"assistant","content":str|null,"tool_calls"?:list},"finish_reason":"stop"|"tool_calls"}]}`。工具分支只有一个 `{"id":本地合成ID,"type":"function","function":{"name":"read_weekly_sales","arguments":"{\"dataset\":\"weekly-sales\",\"view\":\"total\"}"}}`（区域题使用 `region`）。外部网关的调用 ID 不回传。父级在本地另行验证权限和执行只读工具；模型不能选择权限、数据集、题目不允许的视图或答复接收人。
- 工具续调用必须复用同一 Provider 实例：`messages` 为原始 user + 原样返回的 assistant `message` + `{"role":"tool","tool_call_id":本地合成ID,"content":JSON字符串}`。仅允许公开合成值：总计 `{sales:230,refunds:30,net:200}`，区域 `{华东:{sales:150,refunds:20,net:130},华南:{sales:80,refunds:10,net:70}}`。拒绝/错误汇总不外发。本地关联 ID 不外发；上游只看到固定的工具调用关联占位；续答不得再调用工具。父级自行把返回投影为内侧 SSE。
- 可选输入只接受 `stream`（布尔，外发始终 `false`）、`store`（仅 `false`）、`stream_options={"include_usage":true}`、`max_tokens` 或 `max_completion_tokens`（正整数、至多 1024；不透传）、`tools`（省略、空列表，或 `[weekly_tool()]`）。其他字段拒绝。Provider 重建出站 JSON，不透传输入系统/工具说明/ID。`ProviderError.code` 是固定诊断码，不能触发自动重试或回退到别的外部路径。
- 父级固定使用 `qa/evidence/live-native-grant-20261211-a/usage.sqlite`，父目录预先存在；所有会话、进程、重启均使用同一路径，不能更换、清理、还原或按会话新建。SQLite 事务在联网前提交预占；同一题目/步骤只占用一次，失败不退，总计不超过 4 次；本地校验拒绝不联网。账本只存步骤编号，无请求、凭据、会话或原始明细。重启不恢复未完成的工具关联。
- 诊断码：`MODEL_INPUT`（入站非白名单）、`MODEL_CONFIG`（专用文件/目的地或 pin 不合规）、`MODEL_LEDGER`（账本不可用）、`MODEL_REPLAY` / `MODEL_BUDGET`（重复/额度用尽）、`MODEL_TIMEOUT` / `MODEL_TRANSPORT` / `MODEL_HTTP` / `MODEL_RESPONSE`（已占额的上游失败）。HTTPS 验证证书及主机名，不转发重定向；套接字 20 秒超时，外部请求墙钟 60 秒。
- 离线运行：`python -B -m unittest discover -s demo -p "test_live_provider*.py"`。TLS 测试只访问临时回环端口，用本地 OpenSSL 生成一次性证书；其他测试不建任何网络连接。
