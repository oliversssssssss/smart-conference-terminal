"""Capture workers, timestamp alignment and electronic pan/tilt/zoom."""

from collections import deque
from dataclasses import dataclass
import json
import logging
from pathlib import Path
from queue import Empty
from threading import Event, Thread
import time

import cv2
import numpy as np

from .core import DEFAULT_CHANNELS, Calibration, Direction, Speaker, Track, Tracker, crop, match_face
from .devices import AudioBuffer, Vision, audio_device, open_camera
from .native import NativeSRP
from .vad import Gate
from .av04 import Array, localizer
from .focus import MouthMotion, Screen, Votes

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"


@dataclass(frozen=True)
class Audio:
    direction: Direction
    pcm: np.ndarray


@dataclass(frozen=True)
class Video:
    frame: np.ndarray
    tracks: tuple[Track, ...]
    time: float
    fps: float


class Engine:
    def __init__(self, camera, rotation=True, mic_name="MicArray", mic_index=None,
                 channels=DEFAULT_CHANNELS, positions=None, use_gate=False, native_path=None, video_enabled=True):
        self.camera, self.rotation = camera, rotation
        self.mic_name, self.mic_index = mic_name, mic_index
        self.channels, self.positions, self.use_gate = channels, positions, use_gate
        self.native_path = native_path
        self.video_enabled = video_enabled
        self.audio = self.video = None
        self.audio_state = self.video_state = "等待启动"
        self.audio_info = self.video_info = {}
        self.frames = self.read_errors = self.inferences = self.audio_windows = self.faces_max = 0
        self.zero_windows = np.zeros(8, dtype=int)
        self.analysis_ms = deque(maxlen=2000)
        self.vision_ms = deque(maxlen=2000)
        self.buffer = AudioBuffer()
        self.recorder = self.meeting = None
        self.stop_event = Event()
        self.workers = []
        self.audio_history = deque(maxlen=20)

    def start(self):
        if self.workers:
            raise RuntimeError("此采集实例已启动")
        targets = [("audio", self._audio_loop)]
        if self.video_enabled:
            targets.append(("video", self._video_loop))
        else:
            self.video_state = "未启用"
        self.workers = [Thread(target=target, name=name, daemon=True) for name, target in targets]
        for worker in self.workers:
            worker.start()

    def stop(self):
        self.stop_event.set()

    def active(self):
        return any(worker.is_alive() for worker in self.workers)

    def join(self, timeout=3):
        deadline = time.monotonic() + timeout
        for worker in self.workers:
            worker.join(max(0, deadline-time.monotonic()))
        return not self.active()

    def audio_near(self, stamp):
        history = self.audio_history.copy()
        if not history:
            return None
        return min(history, key=lambda sample: abs(sample.direction.timestamp - stamp))

    def _audio_loop(self):
        import sounddevice as sd

        self.audio_state = "打开 WDM-KS / ALSA 输入…"
        try:
            device = audio_device(self.mic_name, self.mic_index)
            gate = Gate.load(MODELS / "speech_gate.json") if self.use_gate else None
            native = NativeSRP(self.native_path) if self.native_path else None
            upright = isinstance(self.positions, Array)
            locator = localizer(self.positions, self.channels, gate, native)
            with sd.InputStream(device=device.index, samplerate=48000, channels=8, dtype="int16",
                                blocksize=960, latency="low", callback=self.buffer.callback) as stream:
                self.audio_info = {"device": device.name, "index": device.index, "api": device.api,
                                   "rate": stream.samplerate, "channels": stream.channels,
                                   "dtype": stream.dtype, "reported_latency_s": stream.latency,
                                   "array": "AV04 front" if upright else "legacy planar",
                                   "dsp_backend": "C++17" if native else "NumPy",
                                   "voice_gate": {"features": gate.feature_set, "threshold": gate.threshold} if gate else None}
                self.audio_state = "已连接"
                chunks = deque(maxlen=3)
                previous = None
                last_callback = time.monotonic()
                while not self.stop_event.is_set():
                    try:
                        number, stamp, data, discontinuity = self.buffer.queue.get(timeout=.15)
                    except Empty:
                        if time.monotonic()-last_callback > 2:
                            raise RuntimeError("音频回调超过 2 秒无数据")
                        continue
                    last_callback = time.monotonic()
                    meeting = self.meeting
                    if meeting:
                        meeting.audio(data)
                    recorder = self.recorder
                    if recorder is not None:
                        recorder.submit("audio", stamp, data)
                    if discontinuity or previous is None or number != previous + 1:
                        chunks.clear()
                    chunks.append(data)
                    previous = number
                    if len(chunks) < 3 or number % 3:
                        continue
                    samples = np.concatenate(chunks, axis=0)[-2048:]
                    started = time.perf_counter()
                    # The last block center is 544 samples after the analysis center.
                    direction = locator.analyze(samples, stamp - 544 / 48000)
                    self.analysis_ms.append(1000 * (time.perf_counter() - started))
                    self.zero_windows += np.all(samples == 0, axis=0)
                    self.audio_windows += 1
                    self.audio = Audio(direction, samples)
                    self.audio_history.append(self.audio)
        except Exception as error:
            logging.exception("音频采集失败")
            self.audio_state = str(error)
        finally:
            if self.audio_state == "已连接":
                self.audio_state = "已停止"

    def _video_loop(self):
        self.video_state = "打开摄像头…"
        capture = None
        try:
            if self.camera is None:
                raise RuntimeError("请选择工业摄像头")
            capture = open_camera(self.camera)
            vision = Vision(MODELS / "face_detection_yunet_2023mar.onnx")
            tracker = Tracker()
            motion = MouthMotion() if isinstance(self.positions, Array) else None
            code = int(capture.get(cv2.CAP_PROP_FOURCC))
            self.video_info = {"source": self.camera, "backend": capture.getBackendName(),
                               "width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
                               "height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                               "nominal_fps": capture.get(cv2.CAP_PROP_FPS),
                               "fourcc": "".join(chr(code >> i & 255) for i in (0, 8, 16, 24))}
            self.video_state = "已连接"
            tracks, timestamps = (), deque(maxlen=61)
            last_detection = -1.
            consecutive_errors = 0
            while not self.stop_event.is_set():
                ok, frame = capture.read()
                stamp = time.monotonic()
                if not ok:
                    self.read_errors += 1
                    consecutive_errors += 1
                    if consecutive_errors >= 15:
                        raise RuntimeError("摄像头连续 15 帧读取失败")
                    self.stop_event.wait(.035)
                    continue
                consecutive_errors = 0
                if self.rotation:
                    frame = cv2.rotate(frame, cv2.ROTATE_180)
                self.frames += 1
                timestamps.append(stamp)
                if stamp - last_detection >= .055:
                    started = time.perf_counter()
                    if motion is None:
                        tracks = tuple(tracker.update(vision.detect(frame), stamp))
                    else:
                        found = vision.detect(frame, with_lips=True)
                        faces = tracker.update([box for box, _ in found], stamp)
                        tracks = tuple(motion.update(frame, faces, found))
                    self.vision_ms.append(1000 * (time.perf_counter() - started))
                    self.inferences += 1
                    self.faces_max = max(self.faces_max, len(tracks))
                    last_detection = stamp
                fps = (len(timestamps)-1) / max(.001, timestamps[-1]-timestamps[0])
                self.video = Video(frame, tracks, stamp, fps)
        except Exception as error:
            logging.exception("摄像头采集失败")
            self.video_state = str(error)
        finally:
            if capture is not None:
                capture.release()
            if self.video_state == "已连接":
                self.video_state = "已停止"

    def metrics(self):
        return {"audio_status": self.audio_state, "video_status": self.video_state,
                "video_enabled": self.video_enabled, "active_channels": list(self.channels),
                "audio": self.audio_info, "video": self.video_info,
                "audio_callbacks": self.buffer.blocks, "queue_drops": self.buffer.dropped,
                "audio_xruns": self.buffer.xruns, "audio_windows": self.audio_windows,
                "zero_windows_per_channel": self.zero_windows.tolist(), "frames": self.frames,
                "read_errors": self.read_errors, "inferences": self.inferences,
                "max_face_tracks": self.faces_max, "fps_window": self.video.fps if self.video else 0,
                "audio_ms": percentiles(self.analysis_ms), "vision_ms": percentiles(self.vision_ms)}


def percentiles(values):
    if not values:
        return {}
    p50, p95, p99 = np.percentile(list(values.copy()), [50, 95, 99])
    return {"p50": float(p50), "p95": float(p95), "p99": float(p99)}


class Presentation:
    def __init__(self, calibration=None):
        self.calibration = calibration or Calibration()
        self.reset_timing()
        self.mode = "wide"
        self.manual_id = None
        self.allow_provisional = False
        self.reason = ""

    def reset_timing(self):
        self.speaker = Speaker(.14 if isinstance(self.calibration, Screen) else .35)
        self.votes = Votes()
        self.region = self.last = self.coordinates = self.skew_ms = self.target = None

    def update(self, video, audio):
        now = video.time
        direction = audio.direction if audio is not None else None
        self.skew_ms = 1000 * (now - direction.timestamp) if direction is not None else None
        recent_tracks = [track for track in video.tracks if now-track.timestamp <= .28]
        allowed = self.calibration.measured or self.allow_provisional
        if self.mode == "auto" and allowed:
            if isinstance(self.calibration, Screen):
                candidate = self.votes.select(direction, recent_tracks, now, self.calibration)
            else:
                candidate = match_face(direction, recent_tracks, now, self.calibration) if direction else None
            self.target = self.speaker.update(candidate, recent_tracks, now)
            self.reason = f"跟随  #{self.target}" if self.target else "等待稳定声源与人脸"
            if isinstance(self.calibration, Screen) and not self.calibration.measured:
                self.reason += "  ·  语音 + 嘴部活动"
        elif self.mode == "manual":
            self.target = self.manual_id if any(t.id == self.manual_id for t in recent_tracks) else None
            self.reason = "手动人脸"
        else:
            self.target = None
            self.reason = "等待标定" if self.mode == "auto" else "全景"
        if self.mode != "auto" or not allowed:
            if self.speaker.candidate is not None or self.speaker.lock is not None or self.votes.history:
                self.speaker = Speaker(.14 if isinstance(self.calibration, Screen) else .35)
                self.votes = Votes()
        height, width = video.frame.shape[:2]
        track = next((t for t in recent_tracks if t.id == self.target), None)
        goal = np.asarray(crop(track.box if track else None, (width, height)), dtype=float)
        if self.region is None or self.last is None or now-self.last > 1:
            self.region = np.array([0, 0, width, height], dtype=float)
        if self.last is not None:
            rate = max(0., min(1., (now-self.last)*4.0))
            self.region += rate * (goal - self.region)
        self.last = now
        x, y, w, h = np.round(self.region).astype(int)
        self.coordinates = (min(max(0, x), width-w), min(max(0, y), height-h), w, h)
        return self.coordinates

    def frame(self, video, audio):
        x, y, w, h = self.update(video, audio)
        return video.frame[y:y+h, x:x+w]


def load_calibration(path, rotation=True):
    path = Path(path)
    if not path.exists():
        return Calibration()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["rotation180"] != rotation:
        return Calibration()
    return Calibration.fit(data["samples"])


def save_calibration(path, samples, rotation=True):
    calibration = Calibration.fit(samples)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"rotation180": rotation, "samples": samples}, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(path)
    return calibration
