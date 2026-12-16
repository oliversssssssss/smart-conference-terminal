# 阶段状态

初始化日期：2026-11-15。只有真实测试命令及其证据可以改变状态。

Windows 已恢复 MA-USB8 的 8ch PCM16 采集，摄像头运行于 720p MJPG。当前阶段与证据见 [Windows 验收报告](../reports/windows_acceptance.md)，早期硬件排障记录见 `results/M0_M1_Hardware_Test_Report.md`。下表记录 Raspberry Pi 实机状态。

| Gate | 状态 | 运行环境 | 证据路径 | 测量值 | 失败原因/下一步 |
|---|---|---|---|---|---|
| M0 SSH/OS | NOT_TESTED | Pi 5 / 4GB（待实测） | — | — | 等待经确认的 SSH 目标 |
| M0 Audio enumerate | NOT_TESTED | — | — | — | — |
| M0 Video enumerate | NOT_TESTED | — | — | — | — |
| M1 Raw 8ch WAV | NOT_TESTED | — | — | — | — |
| M1 Camera capture | NOT_TESTED | — | — | — | — |
| M2 Synthetic GCC | PASS | Windows / WSL | `results/windows/synthetic_acceptance.json`, `results/windows/native_wsl_build.txt` | 720 项合成测角 | Pi ARM 实机待测 |
| M2 Real GCC/DOA | NOT_TESTED | Pi | — | — | — |
| M3 Face detection | NOT_TESTED | Pi | — | — | — |
| M3 Tracking | NOT_TESTED | Pi | — | — | — |
| M4 Calib/Fusion | NOT_TESTED | Pi | — | — | — |
| M4 Smooth ePTZ | NOT_TESTED | Pi | — | — | — |
| M5 Realtime soak | NOT_TESTED | Pi | — | — | — |
| M6 RTP optional | NOT_TESTED | Pi + LAN | — | — | — |
