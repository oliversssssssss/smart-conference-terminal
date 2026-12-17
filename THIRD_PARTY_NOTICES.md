# Third-party notices

| Component | Version verified on Windows | License |
| --- | --- | --- |
| aiohttp | 3.14.5 | Apache-2.0 |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| qrcode | 8.3.1 | BSD |
| Playwright (optional browser testing) | 1.66.0 | Apache-2.0 |
| NumPy | 2.1.2 | BSD-3-Clause |
| SciPy | 1.18.1 | BSD-3-Clause |
| OpenCV Python | 4.12.0.88 | Apache-2.0 for OpenCV, package includes upstream notices |
| PortAudio / sounddevice | sounddevice 0.5.6 | MIT-style / MIT |
| Pillow | 11.0.0 | HPND |
| pygrabber / comtypes | 0.2 / 1.4.16 | MIT / MIT |
| psutil | 7.2.2 | BSD-3-Clause |
| imageio-ffmpeg (recording) | 0.6.0 | BSD-2-Clause wrapper, bundled FFmpeg subject to its own licenses |
| SoundFile (optional training) | 0.14.0 | BSD-3-Clause |

YuNet March 2023 ONNX weights are distributed by [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)
under MIT. The copy of the model notice is in `models/YuNet-LICENSE.txt`.

LibriSpeech ASR Corpus by Vassil Panayotov, Guoguo Chen, Daniel Povey and Sanjeev Khudanpur,
published by [OpenSLR as SLR12](https://openslr.org/12), is available under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The training recipes use resampled, energy-selected excerpts. The room speech
gate mixes them with environmental recordings from the ESC-50 subset described
below. The baseline recipe uses synthetic noise.
The cached source audio is local and excluded from Git. The model JSON identifies the utterances and splits.

The AV04 spatial classifier reuses the speech and environmental splits, with simulated multichannel propagation. The recordings are excluded from the source package.

The room speech gate uses 70 clips from [ESC-50](https://github.com/karolpiczak/ESC-50)
by Karol J. Piczak, *ESC: Dataset for Environmental Sound Classification*,
ACM Multimedia 2015. The selected revision is
`33c8ce9eb2cf0b1c2f8bcf322eb349b6be34dbb6`. The ESC-50 dataset is available under
[CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/). The selection,
source-disjoint folds, and file names are recorded in the model metadata.
