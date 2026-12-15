# DE release lab (`weyai-de-lab-r1`)

Compose-local only. The existing release catalog authenticates the two archived ZIPs and the T05 approval; the existing HTTP control and ledger own review, approval, dispatch reservation and reconciliation. The server does not mount the target install volume: the initializer prepares its permissions, `release-target` writes the installation, and the worker mounts only `current` read-only. Its fixed-verb UDS bridge launches the unmodified receiver and installers as UID/GID 65534:65534. Existing signed target `A-test-linux` and actual Docker container ID bind the installation; no SSH claims, customer service, or real model access.

本轮已实际通过 HTTP 审批和安装；目标上传两个包、执行一次安装。再次请求部署只进行 inspect。查看[完整回执](../../../qa/evidence/docker-three-end-e72006a56d425762/README.md)。当前实例已经安装，不要重发：在项目根运行 `python -IB deploy/docker-lab/lab.py status`。新空的专属实验目标才运行 `python -IB deploy/docker-lab/publish_lab.py EVIDENCE_DIR DIGEST`：输入必须是该目标自身的当前发布摘要以及已分配且无冲突的实验目录；挂起或有不确定副作用时只对账。
