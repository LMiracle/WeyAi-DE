### RC.6 统一 QA 包联验

`dist/WeyAi-DE-2.0.0-rc.6-qa.zip`，1167591850 字节，25 项，SHA256 `1d3befcb61164a69947a49de1c01bce3f28bc6ce24bc673542ae3c5249f69e17`。从固定 RC.5.3 基线复用未变载荷，替换 Server 67b88fdd54b4、Node 95cedb76b2fb 及引用。全包回读、篡改拒绝。仅 QA，不是 v2.0.0 签发。

- `dist/rc6/archive1/compose/result.log` d8623594f32c，退出 0。以该 ZIP 调用 verify_rc53.sh dynamic（输出标签为旧驱动名），包内 stack.sh 实际加载并运行，动态入职、升级前/后及重启后 IM、快照签名验证、撤权和归档重启通过。
- `dist/rc6/archive1/dual/result.log` 4ba4e7c5c15a，退出 0。verify_rc6.py 从该包加载 Server/IM/候选及 Node/Edge，包外隔离拓扑，两场共用测试证书层 Worker 4775779e01af（基于包内 cac2c13700c5，非原镜像字节）。Chrome 正常接管 7a8981697012 → 46758e843555，故障回退 671d3b8330bc，6 条不同消息唯一引用，KB 授权保留及撤销。隔离 HTTPS 模型/KB，非付费调用。测试容器、网络、节点卷与临时标签回收检查通过。
- Windows 附带 RC.5.4 线上客户端，未运行；同机双节点不算异机。D 盘余量 13G，不重复导出大包。

唯一下一动作：RC.7 先固定同版 PC 客户端的隔离接入路径，禁止用线上安装器连接测试环境；开展同候选成员登录、私群聊及附件联验。