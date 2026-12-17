# EE401FZ 智能视频会议终端 · 项目交接

> **2026-12-17 · 多会场版本** [双画面和局域网会议](reports/AV04_MEETING.md) 已集成到 Start_AV04.cmd，支持同网设备扫码入会。35 项回归通过，完成总部与两家分公司本机模拟。真实跨设备链路未验收。

> **2026-12-16 · AV04 竖装终期版** 当前入口 `Start_AV04.cmd`，优先阅读 [本次交付报告](reports/AV04_FINAL.md)。竖装阵列使用前半空间方向余弦搜索、双图 SRP-PHAT 与新训练的单窗可靠度分类器。预览支持嘴部光流辅助、五点屏幕拟合、F11 纯画面和 F9 录像。真人标定未完成。下文中的整圆搜索和四点拟合仅适用于旧版。

> **Windows 本地训练更新** 六路方向算法与新训练的语音门控已完成 Windows 构建和联测。新模型加入 ESC-50 实录噪声，在同一留出集上的平衡准确率为 79.94%。启动器可用 `--gate` 启用。现场中文语音和角度仍需带真值实测。见 [本地训练与运行报告](reports/local_model_training.md)。

> **2026-12-10 更新** 用户修复接线后，CH2 实录已恢复，默认定位改为 CH0～CH5 六路，GUI 和诊断工具均支持显式选择通道及几何。Windows 60 秒音视频采集再次通过，采集末段约 30 FPS，21 项自动测试通过。板端目标改为香橙派。最新部署方法见 [香橙派说明](docs/orangepi_deployment.md)，最新硬件证据见 [本次复测报告](reports/20261210_retest.md)。以下 2026-11-18 内容保留为历史交接快照。

**状态日期** 2026-11-18（北京时间）

**项目目录** `E:/DigitalProject/smart-conference-terminal`

**交接范围** 项目目标、现行实现、复现方式、证据和未完成验收。相对路径均以项目根目录为起点。单独转发本文件可了解项目。运行、修改或审核原始数据时，再提供对应的源码、模型或证据。

## 1. 项目目标和现状

本项目用麦克风阵列和固定工业摄像头实现自动发言者特写。目标场景为三人同框，系统根据发言方向选择当前发言者，换人或移动时平滑跟随，短插话或方向不清楚时避免频繁切换。特写由画面裁切完成，称为电子云台 ePTZ。原定部署 Raspberry Pi 5，因 Pi 暂时无法正常工作，用户要求先在 Windows 上推进。

Windows 已打通真实音视频采集、自研定位、人脸检测与跟踪、视听关联和裁切，提供全景、按 ID 手动特写和自动跟随的 GUI。**现场绝对角度精度、实际安装标定后的三人选人效果、Pi 实机仍待验收。** RTP 推流、降噪和 AEC 属于核心链路通过后的 M6 扩展。

## 2. 硬件与通道

| 硬件 | 接入和状态 |
| --- | --- |
| Sipeed MicArray D80 | 6 个外围麦和 1 个中央麦。外围阵列建模半径 40 mm。 |
| Sipeed MA-USB8 | USB 接主机，Windows 名 `MicArray`，VID 359F / PID 3400。WDM-KS 实测为 48 kHz、8ch、PCM16。 |
| D80 至 MA-USB8 | 用户报告 `VIN→5V`、`GND→GND`、`MIC_WS→WS`、`MIC_CK→BCK`、`MIC_D0…D3→D0…D3`。这份接线记录与实际 PCM 方位均需定向验证。 |
| 杰锐微通 UVC 工业摄像头 | 当前为 Windows 的 `USB Camera`（VID 0BDA / PID 5823），另有 `USB2.0 HD UVC WebCam`。DirectShow 实测 1280×720、MJPG、约 30 FPS。当前安装默认旋转 180°，商品型号和实际 USB 链路速率未独立核实。 |
| Raspberry Pi 5 4 GB | 目标系统为 64 位 Raspberry Pi OS / Debian 系。尚无已验证 SSH 目标或 Pi 实机结果。已交叉构建 ARM64 DSP 库。 |

原设计计划使用 CH0–CH5 六路外围原始 PCM。Windows 曾报 Code 10，用户刷固件后恢复枚举；历史共享模式录音出现八路高度相似，因此改用 WDM-KS。CH2 在多次实录及长测中全零，根因未定位。按用户要求先跳过 CH2，当前使用 CH0、CH1、CH3、CH4、CH5 做定位和语音门控。原始 PCM 保留八路，CH6/CH7 在当前算法中均不参与，实际固件语义待核对。其余五路观察到非零和录音统计差异，外围麦与 PCM 的**物理方位、极性和独立性**仍待固定声源验证。

## 3. 现行技术路线

```text
D80 → MA-USB8 → 八路原始 PCM → SRP-PHAT DOA ┐
                                           ├→ 时间与空间关联 → 发言者锁定 → 平滑 ePTZ → GUI
USB UVC → 视频帧 → YuNet 人脸检测 → ID 跟踪 ─┘
                          现场标定提供 DOA 到图像横坐标的映射
```

### 音频与定位

- Windows 同时匹配设备名和 WDM-KS API，打开前验证 8ch、48 kHz、int16，确保唯一匹配。Linux 入口匹配 ALSA。PortAudio 每块 960 样本（20 ms），回调进入容量为 6 的有界队列。队列满时淘汰旧块并计数，序号不连续或 xrun 时清空拼窗缓冲。正常每 3 块分析一次，约 16.7 Hz，取最新连续的 2,048 个样本。
- 先去直流、算 RMS、剔除低电平通道，再加 Hann 窗并补零至 4,096 点 FFT。对每个有效麦对计算互谱，做 PHAT 归一化，保留 200–7,500 Hz，IFFT 获得 GCC-PHAT。以麦距和 343 m/s 限定时延，按预测分数样本延迟取线性插值，多对聚合为 SRP 得分。五路最多 10 对，完整六路最多 15 对。搜索角度为 `[-180°,180°)`、步长 2°。低电平、有效路数不足或方向峰竞争过强时可返回无方向。
- 约定阵列 +Y 为 0°、+X 为 +90°，记作 `atan2(x,y)`。CH0–CH5 初始配置为 `[90,30,330,270,210,150]°`。诊断及离线测角可用 `--geometry` 指定按 PCM 顺序排列的六组 `[x_m,y_m]`。初始几何仅为算法配置。
- 默认以 NumPy 计算。可选 C++17 共享库经 `ctypes` 执行同一套 SRP 打分。采集、视觉、融合和 GUI 由 Python 管理。
- 可选语音门控默认关闭。特征含对数 RMS、三段频带能量占比、归一化频谱熵和峰值占比，经标准化及逻辑回归输出概率。启用时使用有效通道预测概率的中位数。权重来自 LibriSpeech 朗读和合成数据，存于 `models/speech_gate.json`。

### 视频与融合

- DirectShow 枚举和 OpenCV 采集支持当前工业摄像头。代码最后请求 MJPG，早期协商成 YUY2 时实测约 10 FPS。Linux 接口用 V4L2，支持按稳定设备路径选取。
- 人脸检测用 OpenCV Zoo 预训练 YuNet 2023mar ONNX，由 `FaceDetectorYN` 离线推理。输入按比例缩至 480 px 宽，触发间隔至少 55 ms。框以归一化 `(x,y,w,h)` 表示。跟踪以中心距离和 IoU 为成本，用匈牙利算法匹配，平滑更新并淘汰过时框。ID 只在当前会话中临时使用。
- 音视频共享单调时钟。视频帧从音频历史中选时间最近的方向。关联时要求时戳差 ≤250 ms、DOA 置信度 ≥0.23，并比较预测横坐标到人脸中心的距离。两个人脸距离接近时不触发新候选。内部时戳差和物理端到端延迟分别测量。
- 实测标定用 `(估计DOA, 归一化人脸中心x)`。至少 4 个不同的前向角度，横坐标须单调，使用分段线性插值，区间外无映射。文件按摄像头和旋转状态保存在 `config/calibration_*.local.json`。当前无已归档现场标定。
- 默认全景。手动特写按临时 ID。自动跟随默认需要实测标定，可显式开启未标定试用，默认投影假设水平视场 70°、偏航 0°。新候选约持续 0.35 s 才锁定，最短锁定时间约 0.65 s，证据中断约 1.05 s 或目标失效后回退。ROI 按人脸框扩展，约束画面比例与边界，位置和缩放平滑更新。
- GUI 由 Tk/OpenCV/Pillow 实现，显示画面、ID、声源角、采样率、实际 FPS、通道电平、波形与 FFT。停止、`Esc` 或关闭会停止采集并释放设备。

## 4. 里程碑与证据

| 阶段 | 已达到的范围 | 数据及尚待验证的部分 |
| --- | --- | --- |
| M0 设备 | Windows 通过，Pi 实机阻塞 | 两个目标设备 Windows 枚举正常。[USB 清单](results/hardware/usb_devices_20261118_001441.txt) |
| M1 真机采样 | Windows 通过，物理映射待验 | 8ch PCM16 48 kHz。有 10 s 原始实录。五路的非对角 Pearson 相关系数约 −0.351～0.392，仅代表该录音。摄像头 20 s 收到 514 帧，末段 29.99 FPS，读取错误 0。[联测](results/windows/live_mjpg_20s.json) · [回放统计](results/windows/replay.json) |
| M2 声源定位 | 合成通过，真实绝对角误差待测 | 五/六路、24 角度、0/10/20 dB SNR、每组合 5 个种子，共 720 次。各组 P95 ≤2°。实录回放缺少角度真值。[合成报告](results/windows/synthetic_acceptance.json) |
| M3 人脸和跟踪 | 单人实际视频回放通过，多人待测 | 301 帧中 212 帧检出人脸，最多 1 个同时跟踪目标。缺逐帧真值，212/301 仅为检出帧占比。交叉、遮挡、转头和 ID 切换待测。[回放统计](results/windows/replay.json) |
| M4 选人和 ePTZ | 模拟通过，真人三人试验待测 | 30 轮模拟均锁定，首次锁定 P95 0.40 s，误切 0。实际安装标定和真人锁定率未测。[合成报告](results/windows/synthetic_acceptance.json) |
| M5 实时稳定性 | Windows 采集通过 | 30 分钟无窗口实采 53,931 帧、90,148 音频回调。xrun、程序队列丢块、相机读错均为 0。稳态 FPS 中位数 30.00、RSS 中位数 152.14 MiB。驱动内部丢帧不可读，温度未获取。GUI 及 C++17/门控另做实机短测。[长测汇总](results/windows/soak_summary.json) · [性能曲线](results/windows/soak_performance.png) · [GUI 实测](results/windows/gui_final.json) · [原生短测](results/windows/live_native_gate.json) |
| M6 扩展 | 计划 | M4 实地通过后考虑 RTP/H.264/Opus、音画同步、NS 和采用远端播放参考的 AEC。 |

**自动测试与模型。** 加载 Windows C++17 DLL 后 18 项测试通过。Windows 和 WSL 各对照 48 组输入、8,640 个方向得分，两后端最大绝对差 1.67×10⁻¹⁶。WSL x86_64 已编译并运行 CMake 原生测试，ARM64 库只核对了 ELF 架构。YuNet 用固定版本的预训练权重，安装时校验 SHA-256。语音门控训练含 15 位朗读者的 1,797 个语音窗和合成数据；独立测试为另 11 位朗读者的语音与合成噪声，共 2,358 窗。平衡准确率 89.86%，语音召回 91.69%，负样本召回 88.04%。真实会议环境性能待测。[自动测试](results/windows/unittest.txt) · [原生对照](results/windows/native_parity_windows.json) · [训练日志](results/windows/trained_model_summary.txt) · [ARM64 检查](results/windows/native_arm64_format.txt)

## 5. 源码与数据入口

| 路径 | 用途 |
| --- | --- |
| [Start_Conference.cmd](Start_Conference.cmd)、[gui.py](python/conference/gui.py) | 启动器、镜头模式、标定采点和现场事件记录。 |
| [devices.py](python/conference/devices.py)、[runtime.py](python/conference/runtime.py) | 设备选择、采集线程、时间戳与状态。 `Engine` 产出 `Audio(direction,pcm)` 与 `Video(frame,tracks,time,fps)`，`Presentation` 提供裁切区域。 |
| [core.py](python/conference/core.py)、[vad.py](python/conference/vad.py) | 定位、可选语音门控、标定、跟踪、视听关联和切镜。 `Direction(angle,confidence,pairs,timestamp,speech,levels)` 中 `angle=None` 表示无有效方向，`Track(id,box,timestamp)` 提供视觉候选。 |
| [CMakeLists.txt](CMakeLists.txt)、[srp.cpp](src/audio/srp.cpp)、[native.py](python/conference/native.py) | C++17 库、CTest 和 Python 绑定。本机产物为 `build/native/ee401_srp.dll` 与 `build/pi-arm64/libee401_srp.so`。 |
| [diagnostics.py](python/conference/diagnostics.py)、[field.py](python/conference/field.py) | 真机联测、WAV/视频回放、标定拟合、现场测角与发言评分。 |
| [tests](tests)、[scripts](scripts) | 单测、合成验收、原生分数对照、依赖安装、模型训练、性能统计和 Pi 只读预检。 |
| [README.md](README.md)、[验收报告](reports/windows_acceptance.md)、[标定说明](docs/camera_calibration.md) | 启动手册、完整证据和现场操作。[变更记录](docs/change_log.md)保留硬件和固件排障历史。 |

- 原始 WAV 为 48 kHz、8ch、16 位。现场测角 CSV 为 `angle_deg,wav,distance_m,notes`，角度是独立真值，`wav` 路径相对 CSV 所在目录。
- 标定 CSV 为 `angle_deg,image_x`，角度是估计 DOA，`image_x` 为画面横坐标比例 [0,1]。拟合与独立测角使用不同数据口径。可用 `conference.diagnostics calibrate <csv> --output <json>` 拟合，输入至少 5 个合格点时可获得内部留一交叉验证结果。
- 发言试验为 JSONL，`truth` 由记录员标记当前人脸 ID，`frame` 记录模式、镜头目标、裁切和内部时戳差。统计时保留无估计和未锁定案例。
- `config/hardware.example.yaml` 是原方案模板。当前 Windows GUI 以实际输入设备名、代码默认值和本机标定 JSON 运行。

## 6. Windows 复现方法

本机已有虚拟环境。新机器需要带 Tk 的 Python 3.10+。在 PowerShell 中进入项目根目录后执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
$env:PYTHONPATH = 'python'
$py = '.venv/Scripts/python.exe'
& $py -m unittest discover -s tests -p 'test_*.py' -v
& $py tests/run_acceptance_simulation.py --output results/windows/synthetic_rerun.json
& $py -m conference.diagnostics live --seconds 20 --output results/windows/live_rerun.json
```

双击 `Start_Conference.cmd`，选 **USB Camera**，点 **启动采集**。默认全景。若有 DLL，运行单测前设置 `$env:EE401_SRP_LIB = (Resolve-Path 'build/native/ee401_srp.dll').Path` 可启用原生对照。启动器接受 `--native build/native/ee401_srp.dll`。

安装脚本校验 YuNet 权重。复现当前语音门控需安装 `soundfile`，再运行 `& $py scripts/train_speech_gate.py --cached-only`。没有本机语料缓存时可去掉 `--cached-only` 获取公开语料。只运行软件时可直接用交付权重 `models/speech_gate.json`。

## 7. 接手后的验收顺序

1. **物理映射与真实 DOA。** 用固定声源和独立量取的角度，至少 5 个方位，每方位至少 5 次，记录距离、环境、阵列朝向和设备信息。用 `& $py python/windows_audio_probe.py --record --api "Windows WDM-KS"` 采集。整理清单后用 `& $py -m conference.field doa results/field/doa_manifest.csv --output results/field/doa_score.json`。报告有效估计覆盖率、绝对误差中位数、P95 和缺失结果。原方案的中位绝对误差目标 ≤15°，尚未取得现场成绩。
2. **标定与真人三人链路。** 固定相机与阵列，让一个人依次在至少 5 个常用画面位置站立并持续发声，等角度稳定后在 GUI 采点，拟合保存，再用独立位置复核。用 `.\Start_Conference.cmd --events results/field/speaker_events.jsonl` 进入实测，切到 **自动跟随**。三人轮流发言至少 30 次，记录员在每次发言起点按人脸 ID 对应的 1–9 键。用 `& $py -m conference.field speaker results/field/speaker_events.jsonl --output results/field/speaker_score.json` 评分，另记录实际切换延迟、遮挡时 ID 切换及回到全景行为。原方案目标为正确选择率 ≥85%、初锁 P95 ≤1.5 s。
3. **Pi 实机。** 获得用户确认的 SSH 目标后运行 `scripts/remote_preflight.sh`，实查系统、USB 拓扑、ALSA 设备、V4L2 模式、温度和降频。用 `scripts/setup_linux.sh` 建立环境，按 [README](README.md) 的 CMake 步骤构建。 `conference.diagnostics live` 可传 `--mic-name`、`--camera-path`、`--native`。在板上独立测格式、帧率、资源和稳定性。
4. **扩展。** 现场主链路通过之后再评估局域网 RTP、H.264/Opus、降噪、AEC 和 Linux 性能分析。当前设备层使用系统 USB Audio / UVC 接口。

## 8. 文件流转与证据口径

- 本文记录项目现状。后续操作以用户在目标会话中明确提出的请求为准。当前按五个有效外围通道推进。接线、固件、重装和系统或网络设置需由用户另行授权。
- 本状态快照时 Git 尚无首个提交，当前工作树为实际交付。需要继续改代码时请同时提供源码、入口和门控 JSON。`build/`、`results/`、`artifacts/`、`.venv/`、ONNX 和本地标定文件受 Git 忽略。可按安装和构建说明生成模型或二进制，原始测试证据需按需共享。
- 转发本文即可提供上下文。附件优先用去身份化 JSON/CSV 指标，凭据、个人录音及人脸视频可留在本机。
- 原需求基线为本机 `D:/下载/01_项目执行主文档_Codex.md`。当前实现以源码为准，验收以对应证据为准。合成、实录回放、设备长测和现场带真值实验分别归档。[完整验收报告](reports/windows_acceptance.md)
