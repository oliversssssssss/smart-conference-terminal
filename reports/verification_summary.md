# 验证摘要

2026-11-15：本机未识别到 Pi 的 SSH 目标，`raspberrypi.local` 未解析。没有发起连接，以下硬件和桌面项目均未测试；本机检查记录见 `artifacts/M0/local_connection_check_20261115.txt`。

| 本次检查 | 状态 | 原因 |
|---|---|---|
| SSH | BLOCKED | 等待已知目标与用户名 |
| Raspberry Pi | NOT_TESTED | 等待 SSH |
| MA-USB8 | NOT_TESTED | 等待 SSH |
| Camera | NOT_TESTED | 等待 SSH |
| Remote Desktop | NOT_TESTED | 等待 SSH 和桌面会话检查 |
| Camera Preview | NOT_TESTED | 等待摄像头与桌面检查 |

| 项目 | 证据类型 | 状态 | 日志路径 | 实测数字 | 备注 |
|---|---|---|---|---|---|
| M0 USB | REAL | NOT_TESTED | — | — | 等待 SSH/设备 |
| M1 8ch Audio | REAL | NOT_TESTED | — | — | — |
| M2 synthetic DOA | SYNTHETIC | NOT_TESTED | — | — | 本机未发现 cmake，尚未测试 |
| M2 real DOA | REAL | NOT_TESTED | — | — | — |
| M3 Camera Tracking | REAL | NOT_TESTED | — | — | — |
| M4 Active Speaker | REAL | NOT_TESTED | — | — | — |
| M5 30min Stable | REAL | NOT_TESTED | — | — | — |
| M6 Network Optional | REAL | NOT_TESTED | — | — | — |
