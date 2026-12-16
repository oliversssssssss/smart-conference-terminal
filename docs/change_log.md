# 变更记录

## 2026-11-15 — 本地工程骨架初始化

- 创建 C++17/CMake、配置、源代码、测试、文档、证据和报告目录。
- 创建本地硬件配置示例和 Git 忽略规则。
- 初始化所有 Gate 为 `NOT_TESTED`；未执行树莓派连接、设备枚举或硬件测试。
- 校验了 22 个规定目录、16 个基础文件和 Git 忽略规则。
- 尝试本地 CMake 配置时发现 `cmake` 命令不可用；未安装依赖，synthetic 测试维持 `NOT_TESTED`。

## 2026-11-15 — SSH 和硬件预检准备

- 检查本机 SSH 配置、known_hosts、SSH agent 与 `raspberrypi.local` 解析，未找到可确认的 Pi 目标。
- 新增 `scripts/remote_preflight.sh`，用于获取只读硬件和图形会话信息；尚未在 Pi 上执行。
- 本机检查记录保存在 `artifacts/M0/local_connection_check_20261115.txt`。

## 2026-11-15 — Windows 硬件 Bring-up

- 新增只读 Windows PnP 设备清单脚本和音视频探测脚本；项目内虚拟环境安装 `sounddevice`，复用已有 OpenCV、NumPy、pygrabber 等库。
- USB MicArray 枚举成功但音频接口 Code 10，PortAudio 未暴露对应输入；没有录制或伪造 8 通道数据。
- `USB Camera` 在 1280×720 MJPEG 下完成 10 秒真实采集，实测约 29.974 FPS；设备型号身份仍待用户确认。
- 实测报告与证据位于 `results/`，该目录已由 Git 忽略。
- 用户完成麦阵换口后复测：USB Hub #4 端口从 1 变到 2，仍报 Code 10；已保存 PnP 事件。根据用户“内置相机被遮挡、工业相机能拍到人”的说明和实际截图，初步将 `USB Camera` 对应工业摄像头，画面倒置且偏模糊。
- 用户再次换口后，父设备为 Windows USB 根集线器，音频接口仍报 Code 10，PortAudio 仍无 MicArray 输入；已保存新一轮设备与事件日志。
- 用户更换 USB 线后再次复测，设备重新枚举但音频接口 Code 10 仍在；保存本轮 USB 和音频枚举日志。
- 用户再次换到 USB 根集线器的 Port 6，MicArray 仍报 Code 10；本轮此前测试用 `USB Camera` 未被枚举，原因未确认。

## 2026-11-16 — 刷新固件后复测

- 用户操作烧录；工具回读 SHA-256 一致并报告 All Success。重启后 MicArray 音频接口已正常枚举。
- WASAPI 共享模式录制 8ch，通道高度相关；WDM-KS 对照录制得到不同通道但 CH2 全零，保存 WAV、波形和频谱。
- 下载官方 Audacity 4.0.2 便携版，校验 SHA-256；在当前 Windows 桌面创建快捷方式。未更改驱动或系统安全设置。
- 用户紧固接线并报告阵列灯亮后，再次经 WDM-KS 录制 10 秒；CH2 仍全部为零，其他 CH0–CH5 通道非零，证据保存在 `results/audio/`。
- 用户更换 `MIC_D1 → D1` 连线后复测，CH2 仍全零；WDM-KS 实录及波形已保留。
- 用户再度复测后检查 WAV 并进行 DirectSound 对照：WDM-KS 中 CH2 全零，DirectSound 八路高度相似；目前不能确定具体根因。

## 2026-11-18 · Windows 端实现与验收

- 以 DirectShow 和 WDM-KS 接入相机与麦阵。修正媒体格式协商顺序，复测达到 720p MJPG 约 30 FPS。
- 实现 SRP-PHAT、三种镜头模式、视听标定、YuNet 人脸跟踪和平滑 ePTZ。C++17 DSP 可作为本地共享库加载。
- 训练语音门控，在按说话人独立划分的数据上核对误差；实现现场试验打分。
- 执行合成、回放、实机 GUI 和连续采集，证据和交付条件见 [Windows 验收报告](../reports/windows_acceptance.md)。
