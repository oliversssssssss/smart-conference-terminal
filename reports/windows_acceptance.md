# EE401FZ 智能视频会议终端 Windows 验收报告

测试日期 2026-11-18。平台为 Windows、Sipeed D80 + MA-USB8 和 UVC 摄像头。应用采用 Python + Tk/OpenCV，C++17 实现可选的 SRP-PHAT 计算后端。原始输入保留 8 通道，定位使用 CH0、CH1、CH3、CH4、CH5。通道屏蔽只作用于定位与展示。

## 启动

双击项目根目录的 [Start_Conference.cmd](../Start_Conference.cmd)，选择 **USB Camera**，点 **启动采集**。全景可直接使用。需要试用自动跟随时，按 [标定流程](../docs/camera_calibration.md)采点。已完成标定后可直接选 **自动跟随**。

## 验收矩阵

| 阶段和测试 | 结果 | 实际结果与证据 |
| --- | --- | --- |
| M0 Windows USB 枚举 | PASS | MicArray（VID 359F / PID 3400）和 USB Camera（VID 0BDA / PID 5823）均为 OK，当前枚举无活动设备问题条目。[PnP 台账](../results/hardware/usb_devices_20261118_001441.txt) |
| M1 MA-USB8、8 通道 PCM | PASS | WDM-KS 实测 48,000 Hz、8ch、PCM16。20 s 期间收到 991 个回调、330 个分析窗，未报溢出或队列丢块。[联测](../results/windows/live_mjpg_20s.json) · [既有 10 s 原始 WAV](../results/audio/raw_8ch_48k_20261116_223328.wav) |
| M1 通道有效性 | 已按范围屏蔽 CH2 | 实采 330 个窗都确认 CH2 全零。CH0、CH1、CH3、CH4、CH5 每窗均出现非零样本。历史录音的这五路非对角 Pearson 相关系数范围 −0.351～0.392。相关性反映这段录音，物理麦克风与 PCM 通道对应待定向验收。[回放统计](../results/windows/replay.json) |
| M1 摄像头实时采集 | PASS | DSHOW 相机 `USB Camera`，1280×720 MJPG。20 s 总计 514 帧，末段滑窗 29.99 FPS，读取错误 0。启动前几秒用于打开设备和初始化模型；驱动内部丢帧计数不可读取。[联测](../results/windows/live_mjpg_20s.json) |
| M2 GCC-PHAT、DOA | PASS · 合成 | 已知延迟 −8、−4、0、+4、+8 样本。5/6 路、全圆 24 角度、3 个 SNR、每位置 5 个种子，共 720 次。所有组的 P95 ≤2°。另测弱信号、两角度竞争、空窗和失效通道。[模拟结果](../results/windows/synthetic_acceptance.json) |
| M2 真实定向误差 | NOT TESTED | 已做硬件输入与本地 WAV 回放。现场的独立通道顺序、5 位置 × 每位置 5 次角度真值尚无数据，实测角误差留空。[测角入口](../README.md#测试入口) |
| M3 视觉检测与跟踪 | PASS · 单人录制回放 | 导入现有 UVC 录制，301 帧中 212 帧检出人脸，最多 1 条同时跟踪轨迹。多人交叉、遮挡及 ID-switch 需要实地数据。[回放统计](../results/windows/replay.json) · [原视频](../results/camera/camera_test_20261115_194812.mp4) |
| M4 标定、跟随、平滑裁切 | PASS · 合成 / NOT TESTED · 真人定量 | 三位置轮换 30 次模拟，30 次锁定，P95 0.40 s，误切 0。现场相机与阵列投影点、真人三人轮流发言和实际锁定率尚无标注。[模拟结果](../results/windows/synthetic_acceptance.json) · [标定步骤](../docs/camera_calibration.md) |
| GUI 真机预览与关闭 | PASS | 用交付启动器打开窗口，交付版 C++17 路径处理 100 个音频分析窗，向窗口呈现 80 帧实时画面，停止后释放两个设备。默认 NumPy 路径也已实测。[初测](../results/windows/gui_real.json) · [交付版](../results/windows/gui_final.json) |
| M5 连续采集（Windows x64） | PASS · 采集稳定性 | 实测 1,800.01 s，视频 53,931 帧，音频 90,148 个回调。音频溢出、程序队列丢块、视频读取错误均为 0，正常释放设备。温度未获取。[汇总](../results/windows/soak_summary.json) · [性能 CSV](../results/windows/soak_30min.csv) · [曲线](../results/windows/soak_performance.png) |
| M6 RTP / NS / AEC | NOT TESTED | 按方案由 M4 现场验收触发。 |
| Raspberry Pi 5 | BLOCKED · 实机 | 已构建 ARM64 DSP 库并检查为 ELF64/AArch64。WSL Ubuntu x86_64 上 CMake 和原生单测通过。Pi 的 ALSA、V4L2、性能和降频需要在 Pi 上记录。[构建日志](../results/windows/native_wsl_build.txt) · [ARM64 产物检查](../results/windows/native_arm64_format.txt) |

## 模型

- **YuNet 2023mar** 用于画面人脸检测，采用技术方案允许的 OpenCV Zoo 预训练权重。模型安装脚本固定发行版本和 SHA-256，已通过实际录像推理。跟踪器以像素位置和 IoU 维护临时 ID。[YuNet 官方资料](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
- **语音门控** 是本轮训练的二分类模型。训练集含 15 位朗读者的 1,797 个语音窗、1,797 个匹配数量的合成负样本及 1,200 个额外合成窗口。独立测试集含 11 位不同朗读者，语音和合成噪声各 1,179 个窗口。平衡准确率 89.86%、语音召回 91.69%、负样本召回 88.04%；纯合成模型在同一测试上的平衡准确率为 67.73%。语音源为能量筛选的英语朗读片段，合成噪声覆盖白噪、粉噪、嗡声、风扇近似、瞬态和静音。GUI 以可选开关加载此模型。[训练日志](../results/windows/trained_model_summary.txt) · [交付权重和样本清单](../models/speech_gate.json) · [LibriSpeech 原始资料](https://openslr.org/12)
- **角度到图像 x** 使用现场数据做单调拟合，可在 GUI 按摄像头和旋转方向保存。纯离线曲线用于验证代码；现场模型以实机采点生成。说话者状态机和裁切算法由阈值、时间和坐标驱动。

复现本轮有语音数据训练时，在已准备好项目环境的 PowerShell 下执行：

```powershell
$env:PYTHONPATH = "python"
.venv/Scripts/python.exe -m pip install soundfile
.venv/Scripts/python.exe scripts/train_speech_gate.py --cached-only
```

本机缓存保存已成功取得的 26 个 LibriSpeech 源片段。新机器可去掉 `--cached-only` 下载并训练，训练命令会报告缺失片段和实际采用的说话人。以已交付模型 JSON 的 `sources` 核对本次语料。

## 测试覆盖与质量边界

- 18 项自动测试通过，覆盖设备选择、拒绝默认麦克风、采集线程异常、队列溢出、音频方向符号、边界时延、缺失通道、多峰拒绝、追踪排序及过期、视听间隔、标定持久化、宽景/手动/自动裁切和现场打分。[单元测试日志](../results/windows/unittest.txt) · [角度误差图](../results/windows/synthetic_doa.png)
- Windows 和 WSL 的两份 C++17 库均与 NumPy 对照了 48 个输入、8,640 个方向得分，两份库的最大绝对差均为 1.67×10⁻¹⁶。[Windows 结果](../results/windows/native_parity_windows.json) · [WSL 结果](../results/windows/native_parity_wsl.json)
- 长测使用 NumPy 后端和 GUI 相同的设备采集、YuNet、跟踪及裁切链路，采用无窗口模式。360 个性能采样点中，去除前 30 s 后摄像头滑窗中位数 30.00 FPS，进程 CPU 中位数为单逻辑核计量的 64.0%，RSS 中位数 152.14 MiB、最高 158.91 MiB。稳态首末四分位段的 RSS 中位数分别为 150.75 和 152.50 MiB。本机 ACPI WMI 温度查询被拒绝。[长测逐点日志](../results/windows/soak_30min.jsonl) · [温度查询](../results/windows/temperature_probe.txt)
- 长测测试期间未记录带真值的说话事件，共 53,856 次融合更新，自动锁定帧数 0。发布前另外通过交付启动器核对更新后的竞争峰保护、可选 C++17 构建和设备启动/释放路径的自动测试与短测。[长测原始汇总](../results/windows/soak_30min.json) · [交付产物 SHA-256](../results/windows/deliverable_sha256.txt)
- 交付版同时启用 C++17 和训练后的语音门控进行 15 s 真机联测，采集 367 帧、247 个分析窗，未报音频溢出、队列丢块或视频读取错误，采集结束后正常释放。安装脚本及模型完整性校验也已运行通过。[追加实机测试](../results/windows/live_native_gate.json) · [安装日志](../results/windows/setup_windows.txt)
- 实机时间戳差统计使用音频 ADC 估计时间与相机读到帧的时间。外部拍手或闪光测出的物理音画同步延迟需要现场验证。
- 五路声源定位使用 40 mm 半径及初始通道几何，交付前的合成波模拟远场传播和加性噪声。现场近讲、混响、双讲和物理通道排序可改变估计角度。
- 工业相机按当前 Windows 名称选择并默认旋转 180°。便携运行支持 V4L2 和 ALSA。Windows GUI 已连接真实硬件，监测工具只保存指标；长期采集证据不含新增原始人脸视频或录音。
