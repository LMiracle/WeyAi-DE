# 2.1.0-rc.1 · B 构建验证记录

本机 QA 文件 `dist/WeyAi-DE-2.1.0-rc.1-B-qa.zip`，2834914461 字节，26 项，SHA256 `f218bbcfd62dd83c0a94d02d5dfd001d62b7df1296ee90678ed510e2c07c5e33`。候选按外部哈希和内部清单双重校验，release.json 固定 164 份源码输入和镜像 ID。不是正式发行授权。兼容 IM、Member 沿用既有基线，Windows 是未签名的 2.0.0 兼容安装程序，不是新版或本地 QA 身份入口。

- 构建 B：`dist/rc210/buildB`，40 项控制端、38 项 B Worker、Linux 节点及 go vet 通过。更改了节点版本及新旧节点准入兼容性，部署顺序必须先 Server 再 Node。
- 首次压缩超时。原 RC.1 在 `archive1` 激活报 ENGINE_FAILED：容器继承额外 OCI 标签导致严格标签校验失败。原包禁用。B 去掉 Worker 的额外标签，保留严格校验。
- `archiveB` 600 秒超时，不算通过。超时后只读核对同一员工的版本 2、两份工作区文件和 4 条探测记录；最后的企业解绑未执行。已回收该隔离项目的容器、卷和网络。宿主机遗留的 managed-ra_2qh5e 不得用于交付。
- `archiveB2`：退出 1，日志 SHA256 `cc37c35fe7b7443d48670fb682e64b6aa7c1bab347fb714c92d8bc1ba5376b3f`。包载入、签名激活、Chrome 首次核对、故障回退及工作区首份文件通过；第二次独立 Chrome 登录填写用户名超时，尚未点击第二次核对。已复核 derc4720de89dedb92 的容器、卷与网络无残留。
- `archiveB3`：退出 1。日志 SHA256 `3702875fded3d6fcf6fed876ec586b1057165104e3c42e0b5506e207870b33a1`。四次独立任务均对上页面和回执，恢复、二次执行与解绑隔离完成，但观察进程退出 30 秒超时，不能判整轮通过。容器、卷、网络已核对清理。`observer1` 空白页复现退出超时，`observer2` 显式关闭输入和浏览器上下文后在原期限内退出 0。
- `storeB2`：候选归档重新校验，服务镜像 UID 10001 只读挂载实际发布库，验证 tar.gz 214359734 字节及其 Worker 配置摘要通过。首次 storeB 检查器使用镜像 Python 不支持的 file_digest，改为分块读取，未改镜像。
- `archiveB4`：同一 B 包，`dist/rc210/archiveB4/finish` 为 0，日志 SHA256 `bf7caa907a26dd2a6d5abd56b743c8c6e1b14017119ab59049e4a5c2aab5c2dd`。从 ZIP 校验 164 份输入及载入四镜像；员工 e357074fcdae0c00562d6 在同一容器 dd49bba95663 完成入职、故障回退、回执重放、两次工具执行与文件回读、重启和企业解绑隔离。Chrome 4 次独立请求依次 loaded、active、loaded、active，浏览器观察进程正常关闭。复核 5 项输入指纹和项目 derc47d05c001d369e 容器、网络、卷清理。身份、仓库和模型为隔离服务；未覆盖异机、生产模型、Windows 安装或线上升级。下一项为实际桌面客户端与同候选的交互验证。

## Windows IM 兼容客户端与 RC.1-B 同候选交互

`dist/rc210/pc1/live2/finish` 为 0，日志 SHA256 `5b52d53766e8296471bc6e4da5ff2d029e7fad671876e63c6a978e062961384d`。从 B 包内解出未改写的 2.0.0 安装载荷，ASAR `37b3525a6ca764177280534cfd94baecbd1b87bb84e9a7e1984b471a2b4092c6`；没有运行安装向导。首次 live 回调 400，未发消息；Node 预先捕获 fetch，不能证明该次登录全程本地。修正测试进程代理后 host 和 renderer 均先验证本地随机值，独立用户目录，模拟授权回调，实测 WSS。使用 B4 缓存镜像并复核四个 ID、压缩包、节点和源码。桌面通讯录进入员工 e69363d45d12827471039，发出 m-cfe02e42-9530-447c-a94e-7730ebffa366，屏幕显示回复；独立成员会话按原 ID 核对唯一引用回复 m-d007efcf-7e69-4f61-9c39-1772f0335446、作者、两次技能、编辑与展示工具调用和工作区文件。桌面正常退出。非正式登录或 Windows 安装验收。下一项：从 v2.0.0 在职员工向同一 B 镜像的升级验证。

## v2.0.0 发布清单 → RC.1-B 在职升级

`qa/validation/node20/upgrade_v200_rc210.py`，`dist/rc210/upgrade1/finish` 为 0，日志 SHA256 `bb4591ffeca090ecf820ded70cbedf8032b34a0a9889d426d3bab0377ead19bf`。源端按 v2.0.0/release.json 校验管理端 e2cd0ea875db、Node 95cedb76b2fb、Worker bd96060a1baf；不是历史线上镜像。复用 B 包 IM、Member 和隔离身份、脚本模型。旧版本员工 e4f54ae9faea99406360b 在控制端和节点换版后仍绑定容器 bc034abb22e8。经 autoUpgrade 请求 754122f85b74316ebac50df6d2a5ed17 依次 checking、pausing、snapshot、switching、resuming、done。新容器 ffb8551689d3 使用目标镜像和新卷，旧容器已退出。原私聊历史唯一引用、工作区哨兵文件、模型授权状态及 MemOS 任务时间戳、会话 ID 和向量长度核对通过，不等同于纯记忆召回。追加 office-kit、weekly-report、daily-review 后在原私聊执行，工具账本及文件内容匹配。输入指纹及隔离项目容器、卷、网络清理已核对。未连接生产。下一项：准备同候选人工交互入口与正式发行检查。

## 本地集中验收入口

`py -3 -X utf8 -IBu qa/validation/node20/demo_rc210.py`，仅在具备 B 包、已校验缓存镜像和测试夹具的本机执行。`dist/rc210/preview1/result.log` 已回读独立 Chrome 窗口 READY，员工 ea05163e6152ca02088f2，版本 0，组合插件 1 项、技能 2 项。可在员工行核对运行状态、暂停后调整能力。关闭专用窗口或最长 45 分钟结束，临时数据不保留。尚待人工确认，不代表正式发布。
