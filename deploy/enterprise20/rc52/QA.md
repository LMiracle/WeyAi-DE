# RC.5.2 批量升级 QA

隔离 Docker Desktop；未上线。`deploy/enterprise20/rc52/build.py` 固定 RC.5.1 R2 归档摘要并更新控制端，复用其 Node、IM、Member、目标员工 2.0.0-rc.5.1 和 Windows RC.4.3；Windows 包指向线上，不作为本地客户端验收。`dist/WeyAi-DE-2.0.0-rc.5.2-qa.zip` 共 25 项、1167426146 字节，SHA256 `3be4bab1e93781a32761b4d1f48797fdca592c0ebccf59d973eb97a1e80288a3`。核验实际运行控制镜像 `sha256:4e5297635bb4421ef352a58fc72ea4f8348d75cf94b0bfb905f733d2ed508920`，UID 10001 读取只读挂载 /store、归档摘要与目标一致。

- 管理端 62 项，Chrome 迁移控件回归通过。手动预检先发时另一企业原本抢占，新增用例首红后通过；自动准入检查节点队列待执行的预检、快照、换版和待核实换版。
- `qa/validation/node20/deploy.py --batch52-shared` 双企业同节点，先手动后批次、先批次后手动、等待并释放、历史隔离、网络隔离与镜像回读通过。日志 dist/rc52/reverse1/result.log。
- `--batch52-retry` Chrome 选择节点与当前版本、失败后撤权拒绝、恢复授权重试剩余员工、历史状态与文本搜索、无结果、原成功员工未变通过。日志 dist/rc52/filters1/result.log。
- 重启续跑、取消历史证据为之前镜像 b1b0d0efb747 的专项记录，不计为本 ZIP 重跑。固定及混合模式、空白异机、真实付费模型和 Windows 安装留待后续。

`qa/validation/node20/verify_rc52.sh` dynamic：独立解包、篡改拒绝、只读发布库校验、签名心跳 2/4、单员工批次完成、历史及总览回读、镜像和卷换代、IM 引用回复 1→2→3、带授权重启 25→27、撤权暂停重启 30→32、拒绝恢复、离职归档重启不复活均通过。dist/rc52/bundle1/result.log。QA 项目 derc44b89c7dc03c2 容器、网络和卷清理回读为空。
