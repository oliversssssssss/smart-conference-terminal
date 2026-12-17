"""Explicit hardware selection and bounded capture buffers."""

from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
import sys
import time

import numpy as np


@dataclass(frozen=True)
class Input:
    index: int
    name: str
    api: str
    channels: int


def select_input(devices, host, name, index=None):
    matches = [item for item in devices if item.channels >= 8 and item.api.casefold() == host.casefold()
               and name.casefold() in item.name.casefold() and (index is None or item.index == index)]
    if len(matches) != 1:
        raise RuntimeError(f"需要唯一的 8 通道输入 {name!r} ({host})，找到 {len(matches)} 个")
    return matches[0]


def audio_device(name="MicArray", index=None):
    import sounddevice as sd

    hosts = sd.query_hostapis()
    devices = [Input(i, d["name"], hosts[d["hostapi"]]["name"], d["max_input_channels"])
               for i, d in enumerate(sd.query_devices())]
    host = "Windows WDM-KS" if sys.platform == "win32" else "ALSA"
    device = select_input(devices, host, name, index)
    sd.check_input_settings(device=device.index, channels=8, samplerate=48000, dtype="int16")
    return device


class AudioBuffer:
    def __init__(self, size=6):
        self.queue = Queue(maxsize=size)
        self.blocks = self.dropped = self.xruns = 0

    def callback(self, samples, frames, timing, status):
        self.blocks += 1
        self.xruns += bool(status)
        relative = timing.inputBufferAdcTime - timing.currentTime if timing.inputBufferAdcTime > 0 else 0
        stamp = time.monotonic() + (relative if -.5 <= relative <= .05 else 0) + frames / 96000
        packet = (self.blocks, stamp, samples.copy(), bool(status))
        try:
            self.queue.put_nowait(packet)
        except Full:
            try:
                self.queue.get_nowait()
                self.dropped += 1
            except Empty:
                pass
            self.queue.put_nowait(packet)


def camera_choices():
    if sys.platform == "win32":
        from pygrabber.dshow_graph import FilterGraph

        return list(enumerate(FilterGraph().get_input_devices()))
    paths = sorted(Path("/dev/v4l/by-id").glob("*index0"))
    return [(str(path), path.name) for path in paths]


def select_camera(choices, name="USB Camera"):
    matches = [value for value, label in choices if label.casefold() == name.casefold()]
    if len(matches) != 1:
        raise RuntimeError(f"需要唯一的摄像头 {name!r}，找到 {len(matches)} 个，可在界面选择")
    return matches[0]


def open_camera(source, width=1280, height=720, fps=30):
    import cv2

    backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_V4L2
    capture = cv2.VideoCapture(source, backend)
    if not capture.isOpened():
        capture.release()
        raise RuntimeError(f"无法打开摄像头 {source!r}")
    capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    capture.set(cv2.CAP_PROP_FPS, fps)
    capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    return capture


class Vision:
    def __init__(self, model, width=480):
        import cv2

        self.cv = cv2
        self.width = width
        self.detector = cv2.FaceDetectorYN.create(str(model), "", (320, 320), .80, .30, 100)

    def detect(self, frame, with_lips=False):
        h, w = frame.shape[:2]
        height = max(1, round(h * self.width / w))
        image = self.cv.resize(frame, (self.width, height), interpolation=self.cv.INTER_AREA)
        self.detector.setInputSize((self.width, height))
        _, faces = self.detector.detect(image)
        if faces is None:
            return []
        boxes = []
        for row in faces[:12]:
            x, y, bw, bh = row[:4]
            left, top, right, bottom = np.clip(
                [x / self.width, y / height, (x + bw) / self.width, (y + bh) / height], 0, 1)
            if right > left and bottom > top:
                box = tuple(map(float, (left, top, right-left, bottom-top)))
                lips = (float((row[10]+row[12])/(2*self.width)), float((row[11]+row[13])/(2*height)))
                boxes.append((box, lips) if with_lips else box)
        return boxes
