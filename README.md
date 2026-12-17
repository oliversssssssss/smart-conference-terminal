# EE401FZ 智能视频会议终端

Windows 本机支持 USB 摄像头预览、MA-USB8 多通道采集、声源角度估计、人脸追踪和电子特写。2026-12-10 复测确认 CH2 已有数据，默认启用 CH0～CH5 六路定位，原始采集为 8 路 48 kHz PCM16。当前板端部署目标为香橙派，详见 [部署说明](docs/orangepi_deployment.md)。

## 双画面与多会场会议

双击 **Start_AV04.cmd**，左侧保持全景，右侧显示当前发言人。F3 切换单、双画面。点 **局域网会议 → 开启会议**，用主机浏览器查看分会场，其他设备扫描邀请二维码加入。F9 录制总部节目。详见 [多会场拍摄指南](reports/AV04_MEETING.md)。

## AV04 竖装终期演示

**双击 [Start_AV04.cmd](Start_AV04.cmd)**，自动选择 USB Camera，启用语音与嘴部活动跟随。F1 全景、F2 自动、F9 开始或结束本地 MP4 录像、F11 纯画面。输出位于 `results/recordings`。需要显示左右角度时先运行五点向导。未填实测通道映射时，控制台不会直接把 USB 编号当作物理方位。

[拍摄分镜、训练指标与限制](reports/AV04_FINAL.md) · [竖装几何](config/av04_geometry.json) · [方向可靠度模型](models/av04_focus.json)

## Windows 快速启动

双击 `Start_Conference.cmd`。选择 `USB Camera` 后点 **启动采集**。

独立调音频可运行 `Start_Conference.cmd --audio-only`。故障降级可用 `--channels 0,1,3,4,5` 显式恢复早期五路模式。诊断和离线回放输出 `.directions.csv` 保存每窗方向、置信度、有效麦对数和电平。

在界面勾选 **语音门控**，或用 `Start_Conference.cmd --gate` 启动，可启用已训练的语音模型。当前模型加入了真实环境噪声样本，验证数据和复现方法见 [本地训练报告](reports/local_model_training.md)。

- **全景**显示完整画面和画面内的人脸编号，适合先检查硬件与角度。
- **手动特写**按当前选中的人脸编号裁切。离开画面后平滑回到全景。
- **自动跟随**使用本机标定文件。AV04 未标定时默认启用 **未标定时用嘴部活动**。
- 侧栏显示采样率、摄像头 FPS、声源角度、各通道电平及波形，频谱下拉框选择详细通道。
- **停止**、`Esc` 或关闭窗口都会结束采集并释放设备。

首次部署到新机器时，在项目根目录运行以下命令。需要带 Tk 的 Python 3.10+，Windows 已识别 UVC 和 MA-USB8。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
```

## 视听标定

固定摄像头和麦阵，点击 **五点向导**。画面保留一人，对齐竖线连续说话，按提示移动。通过拟合校验后自动保存。也可手动采集至少五处不同位置后点击 **拟合保存**。更改装配方位或距离后重新标定。GUI 的采点拟合图像投影，独立测角验收需要量取真实角度。

## 测试入口

在 PowerShell 中从项目根目录执行。

```powershell
$env:PYTHONPATH = "python"
$python = ".venv/Scripts/python.exe"
& $python -m unittest discover -s tests -p "test_*.py" -v
& $python tests/run_acceptance_simulation.py --output results/windows/synthetic_acceptance.json
& $python -m conference.diagnostics live --geometry config/av04_geometry.json --seconds 20 --output results/windows/live_new.json
```

AV04 物理测角需先填入经实测的通道映射副本 `config/av04.local.json`。现场 DOA 的清单列为 `angle_deg,wav,distance_m,notes`。每个 WAV 应是 MA-USB8 的八通道 PCM16，路径相对清单，角度来自现场量取。用 `python/windows_audio_probe.py --record --api "Windows WDM-KS"` 逐个录制固定位置。

```powershell
& $python -m conference.field doa results/field/doa_manifest.csv --geometry config/av04.local.json --output results/field/doa_score.json
```

现场选人由记录员在讲话开始时按画面人脸 ID 对应的数字键 1–9。每轮等待至少两秒后换人，三人应均匀轮换。只在自动跟随模式标记，结果包含人工按键误差。

```powershell
.\Start_Conference.cmd --events results/field/speaker_events.jsonl
& $python -m conference.field speaker results/field/speaker_events.jsonl --output results/field/speaker_score.json
```

## 文件与平台

- `python/conference/` 采集、定位、视觉、融合、GUI 和测试入口。
- `tests/` 单元测试、设备故障模拟及合成链路验证。
- `scripts/` 环境安装、模型训练和性能统计。
- `results/windows/` 本机证据，含回放、GUI 验证、性能和模型训练结果。
- `reports/windows_acceptance.md` 验收结果和剩余现场约束。

Linux 移植提供 ALSA/V4L2 的设备选择入口及 `scripts/setup_linux.sh`。可用 CMake 构建本地 C++17 SRP-PHAT 库并运行测试。实际 Raspberry Pi 音视频和采集性能仍待实测。

```sh
sh scripts/setup_linux.sh
cmake -S . -B build/pi -DCMAKE_BUILD_TYPE=Release -DPython3_EXECUTABLE="$PWD/.venv/bin/python"
cmake --build build/pi --parallel
ctest --test-dir build/pi --output-on-failure
PYTHONPATH=python .venv/bin/python -m conference.diagnostics live --camera-path /dev/video0 \
  --native build/pi/libee401_srp.so --seconds 30 --output results/pi/live.json
```

Linux 可用 `--mic-name` 匹配 ALSA 设备名，视频建议选 `/dev/v4l/by-id/…-index0`。无桌面环境可将 `opencv-python` 换成同版本的 `opencv-python-headless`。Windows 构建的库可通过 `Start_Conference.cmd --native <DLL路径>` 加载。

本机已构建 `build/native/ee401_srp.dll`。在装有 Zig 的新环境可用以下命令构建，然后运行相同的测试集。

```powershell
New-Item -ItemType Directory -Force build/native | Out-Null
zig c++ -target x86_64-windows-gnu -std=c++17 -O3 -shared -DEE401_BUILDING_DSP -Iinclude src/audio/srp.cpp -o build/native/ee401_srp.dll
$env:EE401_SRP_LIB = (Resolve-Path build/native/ee401_srp.dll).Path
& $python -m unittest discover -s tests -p "test_*.py" -v
```
