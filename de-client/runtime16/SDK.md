# 共享制品接入 · schema 1

WeyAi-Dsh 仅负责 CLI、SDK、原生依赖和通用模块的构建导出。本仓负责 employee_dsh.py、员工身份、权限、提示、工作区、IM、知识库策略、记忆隔离和容器。两个项目独立发布，不使用相对兄弟仓库路径、运行时 Git 调用或浮动 main。

## DE-Client

制品名和信任摘要以 `sdk.lock.json` 为准，运行协议以 `runtime.lock.json` 为准。当前复用 v2.0.0 已验证的 Linux x64、3.0.0 / engine 0.3.0-rc.2、Node 26.14.0、sdk-preset。仅将既有构件重新封装，不声称重建了上游。将 ZIP 放入 `dist/sdk-inbox/`，从仓库根执行：

```bash
py -3 -IB qa/validation/v16/check_sdk_contract.py dist/sdk-inbox/<SDK文件名> -v
py -3 -IB de-client/runtime16/stage_sdk.py dist/sdk-inbox/<SDK文件名>
py -3 -IB de-client/runtime16/stage_sdk.py
docker build --network none --pull=false -f de-client/runtime16/Dockerfile --target probe -t weyai-de:split-probe .
docker run --rm --network none --tmpfs /tmp:rw,mode=1777 weyai-de:split-probe
docker build --network none --pull=false -f de-client/runtime16/Dockerfile --target worker -t weyai-de:split-worker .
```

导入到全新 `dist/sdk`，已有目录只校验不覆盖；切换版本用新工作树或先归档现有目录。`stage_memory.py` 兼容入口执行同一检查，不再接受源码目录。镜像仍需要已有基础镜像和单独的 PDF wheel。新引擎先在隔离分支更新两份锁和 Dockerfile 内的记忆摘要、依赖链接，再做启动、工具、记忆、授权及迁移回归；不从 SDK 自行更新信任锁。

## DE-IM

`de-im/client/client-kit.lock.json` 固定构建模块版本。将对应 JSON 放在 `dist/sdk-inbox/client-kit-<revision>.json`，或通过 `WEYAI_CLIENT_KIT` 指定单一制品文件。旧 `WEYAI_DSH_SOURCE` 不再生效。员工端的 scopedFetch 和引用限制仅在本仓应用，最终只打包编译后的模块。SDK 与客户端构建输入均不进 Git。

## 本地验证

v2.0.0 已有 SDK 材料按固定摘要回封，40 个文件校验通过。三个契约测试覆盖不兼容、篡改、重复导入和额外条目。新镜像通过离线 SDK 启动及 `DE_QA_SDK_IMAGE=<镜像完整ID> DE_RC7_TEAM=1 DE_RC7_MEMORY=1 DE_RC7_FILES=1` 的 rc7_dynamic.py 回归；使用模拟身份和模型。日志 `dist/sdk-gate1/`。桌面两项生成模块与 v2.0.0 逐字节一致。未推送或部署，不替代正式版本验收。
