# v1.2 resident Cumora 接线

只用于本机 WSL 隔离试点，不替换 v1.0。复用 `de-server/pilot/seat.py` 导入的 `prior`、官方冻结的 Cumora 路由、成员浏览器资产和原生设备配对；没有模型服务，也不访问公网、主机数据库或主机 Redis。

父级在进入临时命名空间前准备 Linux ext4 上的 `/var/lib/weyai-resident/<nonce>`（16–64 位小写十六进制，`root:root`、`0700`），在每次启动的新私有 mount/network/PID 命名空间中绑定到 `/run/resident`，以 `rw,nosuid,nodev,noexec` 重新挂载。保留原 A02 的 `/tmp` 私有可搜索 `noswap` tmpfs、仅 `lo` 网络、已缓存的依赖和 Node 24.14.1/PG16；`61139` 留给 Cumora，不与 worker 共用 UID。不在 Windows 挂载、仓库、用户家目录或共享服务上存状态。

```python
# 由父级添加 de-im/resident 到 Python 导入路径，或按源文件路径导入。
from resident_im import company, enroll

state = Path('/run/resident')
with company(prior, state) as im:
    device, token = enroll(im, prior.rt, {
        'tenant': prior.WORKSPACE, 'employee': prior.EMPLOYEE, 'host': prior.HOST,
    }, state)
    # im.port 是本次的回环端口；im.dm / im.other / im.group 是原有房间。
    # im.owner 与 im._tokens[prior.OWNER] 分别是管理、普通成员会话；勿打印。
    # 在此启动 worker 和 Web；两者必须先于此上下文关闭。
```

完整停止：先关闭 Web/worker，退出 `company` 后等待旧 namespace 的进程退出。再次启动：绑定**同一**磁盘目录到同一路径，重进 `company` 并调用 `enroll`；用新的 `im.port` 启动新的 worker，保持已有设备、设备令牌、成员、房间和历史。设备恢复会经真实 API 和独立 SQL 验证原设备、唯一分配和主机名称；未通过不会再配一次。Redis、心跳观测文件、回环端口不持久化。秘密以 Linux 权限隔离（持久文件 `root:root`、`0600`，不输出、不是加密存储）；不要将状态目录作为日志或附件收集。

不覆盖 WSL 断电、进程强杀留下 PID、首次引导/配对写入一半后的自动修复、版本或机器迁移，以及原生会话过期后换发。上述异常应保留原目录并报告，不要删除或自动重建。Cumora v0.18.10 原生会话仍遵循 14 天 idle / 30 天 hard TTL。

仅隔离技术验证（两次独立 PID/mount/network namespace，不启动用户试用）：

```bash
wsl.exe -d Ubuntu-22.04 -u root -- env WEYAI_RESIDENT_IM_TEST=1 python3 -IB qa/validation/resident-pilot/test_im_restart.py -v
```
