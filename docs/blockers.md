# 阻碍清单

## WAITING_FOR_SSH

未提供或验证 Raspberry Pi 的 SSH host alias 或 `user@LAN_IP`。本机配置中没有可识别的树莓派主机，`raspberrypi.local` 的 DNS 和系统解析均失败，因此尚未发起远程连接。SSH agent 当前未运行，认证方式也尚待确认。

需要用户提供一个已知、可验证的目标；请不要提供密码、私钥内容或 Wi-Fi 密码。

## LOCAL_CMAKE_MISSING

已尝试执行 `cmake -S . -B build`，当前主机未找到 `cmake` 命令。因此本地 CMake 配置和 GCC-PHAT synthetic 测试尚未启动；本次仅建立目录和文档骨架，未安装软件或修改系统环境。
