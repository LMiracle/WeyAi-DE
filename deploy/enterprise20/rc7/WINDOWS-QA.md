# WeyAi IM RC.7 独立 Windows 安装验收

只在获准的、可丢弃的 Windows x64 测试机或虚拟机中运行，使用同一个普通测试账号。不要在正在使用 WeyAi IM 的机器上运行安装器。测试包未签名；系统策略拒绝时停止，不修改安全策略。校验脚本只读，不安装、不卸载、不关闭进程。无需 Python 或 Node。

1. 核对包外提供的 ZIP SHA256，解压到本地新目录，在该目录打开 Windows PowerShell。执行 `Get-FileHash .\WeyAi-IM-Setup-2.0.0-rc.7.exe`，应为 `1804123e1ae3f6c6e55400fec4d9fe24f8ef11b6b439842f0d99b2fce81edd8c`。
2. 执行 `.\check-windows.ps1 -Phase Before`。只有返回 PASS 才继续；发现已有安装、进程或用户配置需更换干净环境。
3. 双击本目录安装器，按默认当前用户目录安装，启动应用。确认企业配置入口可见，不导入生产配置。执行 `.\check-windows.ps1 -Phase Installed`，记录结果。
4. 从托盘退出而非仅关闭窗口。由开始菜单重新启动，保持窗口打开，再执行 `.\check-windows.ps1 -Phase Installed`。确认进程启动时间变化，版本、73 个载荷文件校验通过。
5. 托盘退出，通过系统“已安装的应用”卸载本次测试安装。执行 `.\check-windows.ps1 -Phase Removed`。确认程序目录、注册项及进程已消失；`userProfilePresent` 单独报告用户数据目录，禁止为通过测试手动删除。检查开始菜单和桌面是否仍有本次快捷方式。
6. 保留四次输出及界面观察，注明 Windows 版本、是否遇到系统拦截。不要发送密码、企业配置、日志中的令牌或用户数据。单独的 Payload 检查不能代替上述验收。
