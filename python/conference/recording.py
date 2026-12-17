"""Explicit local clean-feed recording. Capture workers never wait on the encoder."""
from datetime import datetime
import json
from pathlib import Path
from queue import Queue, Full, Empty
import subprocess
from threading import Thread, Event
import time
import wave

import cv2
import numpy as np


class Recorder:
    FPS = 30
    RATE = 48000

    def __init__(self, directory, start=None):
        from imageio_ffmpeg import get_ffmpeg_exe

        self.ffmpeg = get_ffmpeg_exe()
        self.folder = Path(directory)/datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.folder.mkdir(exist_ok=False, parents=True)
        self.path = self.folder/"AV04.mp4"
        self.video_path = self.folder/"camera.tmp.mp4"
        self.wav_path = self.folder/"voice.tmp.wav"
        self.start = time.monotonic() if start is None else start
        self.end = None
        self.packets = Queue(64)
        self.done = Event()
        self.error = None
        self.drops = self.frames = self.samples = self.inserted = self.repeats = 0
        self.worker = Thread(target=self.encode, name="AV04-MP4", daemon=False)
        self.worker.start()

    def submit(self, kind, stamp, data):
        if self.done.is_set() or self.end is not None or stamp < self.start-.03:
            return
        try:
            self.packets.put_nowait((kind, stamp, data))
        except Full:
            self.drops += 1

    def stop(self, stamp=None):
        if self.end is None:
            self.end = time.monotonic() if stamp is None else stamp

    def encode(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        child = None
        try:
            with (self.folder/"encoder.log").open("wb") as log, wave.open(str(self.wav_path),"wb") as wav:
                wav.setparams((1, 2, self.RATE, 0, "NONE", "PCM"))
                command = [self.ffmpeg, "-v","error","-f","rawvideo","-pix_fmt","bgr24",
                           "-s","1280x720","-r",str(self.FPS),"-i","pipe:0","-an","-c:v","libx264",
                           "-threads","3","-preset","veryfast","-crf","18","-pix_fmt","yuv420p",
                           str(self.video_path)]
                child = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log, creationflags=flags)
                last = None
                while self.end is None or not self.packets.empty():
                    try:
                        kind, stamp, data = self.packets.get(timeout=.03)
                    except Empty:
                        continue
                    elapsed = stamp-self.start
                    if kind == "audio":
                        # Stamp denotes block center. Absorb callback jitter but account
                        # for late starts, large interruptions and long-run clock drift.
                        index = round(elapsed*self.RATE)-len(data)//2
                        gap = index-self.samples
                        if gap > 2400 or (not self.samples and gap > 0):
                            wav.writeframesraw(bytes(2*gap))
                            self.samples += gap
                            self.inserted += gap
                        if gap < -2400 or (not self.samples and gap < 0):
                            data = data[-gap:]
                        wav.writeframesraw(data[:,0].astype("<i2").tobytes())
                        self.samples += len(data)
                    else:
                        index = max(0,round(elapsed*self.FPS))
                        if index < self.frames:
                            continue
                        image = cv2.resize(data,(1280,720),interpolation=cv2.INTER_LINEAR).tobytes()
                        while self.frames < index:
                            child.stdin.write(last or image)
                            self.frames += 1
                            self.repeats += 1
                        child.stdin.write(image)
                        last = image
                        self.frames += 1
                if last is None or not self.samples:
                    raise RuntimeError("没有同时收到音视频")
                while self.frames < round((self.end-self.start)*self.FPS):
                    child.stdin.write(last)
                    self.frames += 1
                    self.repeats += 1
                child.stdin.close()
                if child.wait(timeout=45):
                    raise RuntimeError("视频编码失败，请查看 encoder.log")
            # Preserve camera timing. High-pass the independent CH0 take and apply
            # dynamic loudness control without beamformer steering.
            mux = [self.ffmpeg, "-v","error","-i",str(self.video_path),"-i",str(self.wav_path),
                   "-c:v","copy","-af","highpass=f=110,loudnorm=I=-16:TP=-1.5:LRA=11,apad",
                   "-c:a","aac","-b:a","160k","-ar","48000","-t",str(self.frames/self.FPS),"-movflags","+faststart",
                   str(self.path)]
            with (self.folder/"encoder.log").open("ab") as log:
                subprocess.run(mux, check=True, stderr=log, creationflags=flags, stdin=subprocess.DEVNULL,
                               timeout=max(30., self.frames/self.FPS*2))
            if self.path.stat().st_size < 1024:
                raise RuntimeError("输出文件过小")
            self.video_path.unlink()
            self.wav_path.unlink()
        except Exception as exc:
            self.error = str(exc)
        finally:
            if child and child.poll() is None:
                child.kill()
                child.wait()
            try:
                report = {"audio_source":"CH0", "fps":self.FPS, "frames":self.frames,
                          "repeat_frames":self.repeats, "samples":self.samples, "queue_drops":self.drops,
                          "padding_samples":self.inserted, "error":self.error}
                (self.folder/"record.json").write_text(json.dumps(report,indent=2),encoding="utf8")
            finally:
                self.done.set()
