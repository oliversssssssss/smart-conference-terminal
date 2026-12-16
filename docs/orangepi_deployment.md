# 香橙派部署与现场验收

部署目标于 2026-12-10 更新为香橙派。电赛工作区的历史设备是 Orange Pi AI Pro，SSH 用户为 `HwHiAiUser`、主机名为 `orangepiaipro`。实际型号、系统、架构和 Python 版本以本次 SSH 登录后的输出为准。连接参考为 `E:/Competition_Project/ORANGEPI_CONNECTION_GUIDE.md`。

本次 Windows 采集已恢复六路输入，默认 CH0～CH5 参与 SRP-PHAT，USB 原始采集保留八通道。`--channels 0,1,3,4,5` 可以显式使用早期五路模式。GUI、实机诊断和离线评分采用同一默认通道配置。切换通道或几何后重新标定，GUI 的标定文件会随摄像头、通道集合及几何区分。

## 板端检查

先在已经确认身份的板端运行 `bash scripts/remote_preflight.sh`，将输出回传归档。该脚本读取板卡型号、内核、系统、内存、USB 拓扑、声卡、视频节点及通用 Linux 温度文件。单独确认 `python3 --version`、`/usr/bin/python3 --version`、可用磁盘和端口占用，确定这块板的现有电赛程序与工作目录。

独立部署目录建议为 `/home/HwHiAiUser/smart-conference-terminal`。构建和 Python 环境均放在该目录。文件迁移只需源码、安装脚本、CMake、模型与许可证。Windows `.venv` 和 DLL 留在 Windows，Linux 原生库在板端构建。

## 本地项目环境

需要 Python 3.10+、venv、系统 PortAudio、V4L2 和可打开的 USB 音视频设备。以远端检查确认的 Python 路径执行安装。若默认终端处于旧 Conda 环境，可以显式指定系统 Python。

```sh
CONFERENCE_PYTHON=/usr/bin/python3 sh scripts/setup_linux.sh
PYTHONPATH=python .venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
cmake -S . -B build/board -DCMAKE_BUILD_TYPE=Release -DPython3_EXECUTABLE="$PWD/.venv/bin/python"
cmake --build build/board --parallel 2
ctest --test-dir build/board --output-on-failure
```

Python 音视频入口在 Linux 使用 PortAudio 的 ALSA 后端和 OpenCV 的 V4L2 后端。YuNet 使用 OpenCV CPU 推理，C++17 仅提供可选 DSP 打分。板卡的 NPU 后续可另行测性能与适配成本。

## 无窗口调试

先查实际 ALSA 名称和 V4L2 by-id 路径，再替换以下摄像头路径占位符。`--mic-name` 支持名称包含匹配，必须唯一命中支持八通道的输入。

```sh
PYTHONPATH=python .venv/bin/python -m conference.diagnostics live \
  --audio-only --mic-name MicArray --seconds 60 --output results/board_audio.json

PYTHONPATH=python .venv/bin/python -m conference.diagnostics live \
  --mic-name MicArray --camera-path /dev/v4l/by-id/ACTUAL_CAMERA-video-index0 \
  --native build/board/libee401_srp.so --seconds 60 --output results/board_av.json
```

每次实机测试输出 JSON 汇总、JSONL 时序指标、CSV 性能及 `.directions.csv` 定位轨迹。轨迹包括时间、方向、启用的麦对数量、置信度和八路电平，空方向保留为空值。

本地 Windows 的对应音频独立调试入口为 `Start_Conference.cmd --audio-only`。正常模式是 `Start_Conference.cmd`，已连接的工业摄像头选择 `USB Camera`。现场实际安装方位用 `--geometry <JSON>` 输入六组 `[x_m,y_m]`，再收集角度和人脸位置标定。

## 完成条件

1. 板端实采八路、48 kHz、PCM16，逐路核验电平、全零、削波及重复数据。
2. 真实相机模式、FPS、音频溢出、处理耗时和内存通过持续测试，保存原始输出。
3. 至少五个独立量取角度、每处五次的测角实验，报告中位误差和 P95。
4. 实测视听标定和三人轮流发言至少 30 次，记录正确锁定率、锁定时间、误切和目标丢失恢复。

尚未登录时板端项目状态记为待连接。本机算法和合成测试的通过记录保留各自平台标记。
