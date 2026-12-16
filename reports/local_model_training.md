# Windows 本地构建与语音门控模型

训练产物为 `models/speech_gate.json`。Windows 启动器的 **语音门控** 选项会加载该模型。SRP-PHAT 继续以六路音频估计方向，YuNet 使用校验过 SHA-256 的官方预训练权重。门控提供独立的语音概率，实时链路使用有效通道的概率中位数和模型中保存的阈值。

语音材料来自 LibriSpeech，真实环境噪声来自 ESC-50 的 70 段录音，覆盖键盘、鼠标、敲门、时钟、雨、吸尘器和洗衣机。两个语料先统一重采样。朗读片段按 0、5、10、20 dB 信噪比混入本划分的真实环境声音，另保留干净语音、环境噪声和静音。训练、调参、测试分别使用 10、5、11 位互不重叠的说话人。噪声采用官方第 1–3、4、5 折分别训练、调参、测试，脚本核对原始噪声录音来源没有跨折。 [LibriSpeech](https://openslr.org/12) · [ESC-50](https://github.com/karolpiczak/ESC-50)

训练集有 4,320 个窗口，调参集 1,781 个窗口，留出集 2,416 个窗口。模型使用频带能量、频谱分位点、熵、峰值占比和周期性等特征，并以逻辑回归给出语音概率。候选特征及阈值由调参集选择，交付模型阈值为 0.375。

| 留出集指标 | 交付模型 | 上一版模型 |
| --- | ---: | ---: |
| 平衡准确率 | 79.94% | 64.29% |
| 语音召回率 | 79.83% | 93.71% |
| 环境声音及静音识别率 | 80.06% | 34.87% |

新模型在这组数据上减少了把背景当成语音的次数，也增加了语音漏检。0 dB 信噪比的语音召回约 62.1%，键盘声正确过滤率约 63.7%，敲门声约 38.3%。语音样本为英文朗读，指标来自离线混音。门控由 GUI 选项启用，现场中文会议和实测角度精度仍待标注验证。模型文件中保存每种条件的独立统计和全部文件索引。 [训练输出](../results/local_training/training.txt) · [模型](../models/speech_gate.json)

| 本地验证 | 结果 |
| --- | --- |
| 构建及回归 | Windows x64 C++17 库重新构建。22 项自动测试通过，包括模型阈值生效和 NumPy/C++17 对照。 [测试输出](../results/local_training/tests.txt) |
| 合成端到端 | 720 次测角和 30 轮模拟换人通过。 [合成结果](../results/local_training/synthetic.json) |
| 新模型配合六路定位 | 留出语音和真实噪声、模拟六路传播，120 窗中 105 窗输出方向，这些方向的绝对误差中位数 1°、最大 13°。 [录音混合测试](../results/local_training/speech_direction_replay.json) |
| 实录回放 | YuNet 在 301 帧实录里检出含人脸 212 帧。同一份八通道音频的 166 窗没有发言标签，新门控启用时无方向输出。 [回放结果](../results/local_training/replay.json) |
| 实时联测 | 启用新门控与 C++17 后端运行 30 秒，处理音频 496 窗、视频 806 帧，摄像头约 29.94 FPS，溢出、队列丢块和读帧错误均为 0。该段没有发言标签，也无方向输出。 [真机日志](../results/local_training/live_gate.json) |
| 启动器和 GUI | 通过 `Start_Conference.cmd` 加载新门控。GUI 呈现 77 帧并正常释放设备。 [界面验证](../results/local_training/gui_gate.json) |
| 扬声器回采 | 播放期间麦阵中位 RMS 与播放前接近，本次未采到足够清楚的语音用于实体声源验收。 [回采记录](../results/local_training/playback_gate.json) |

在项目根目录可用以下命令复现。训练需已缓存的 LibriSpeech 子集和 SoundFile，上一版权重在这次本机实验的结果目录中保留。

```powershell
$env:PYTHONPATH = 'python'
$python = '.venv/Scripts/python.exe'
& $python -m pip install soundfile
& $python scripts/prepare_room_noise.py
& $python scripts/train_room_speech_gate.py --baseline results/local_training/baseline_gate.json --output results/local_training/retrained_gate.json
.\Start_Conference.cmd --gate
```
