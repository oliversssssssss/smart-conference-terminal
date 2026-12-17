"""Windows operator console for the EE401FZ terminal."""

import argparse
import json
import logging
import math
from pathlib import Path
import time
import tkinter as tk
from tkinter import ttk

import cv2
import numpy as np
from PIL import Image, ImageTk

from .core import DEFAULT_CHANNELS, Calibration, parse_channels
from .devices import camera_choices
from .av04 import Array, bandpass, horizontal, read_layout
from .focus import Screen
from .recording import Recorder
from .layout import dual_view
from .runtime import Engine, Presentation, ROOT, load_calibration, save_calibration

BG, PANEL, INK, MUTED, AMBER = "#15181d", "#20252d", "#f3f5f7", "#a9b4c2", "#ffc471"
MODES = {"全景": "wide", "手动特写": "manual", "自动跟随": "auto"}


class Console:
    def __init__(self, root, events=None, native_path=None, channels=DEFAULT_CHANNELS,
                 positions=None, audio_only=False):
        self.root = root
        root.title("EE401FZ 智能视频会议终端")
        root.geometry("1180x760")
        root.minsize(840, 690)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.upright = isinstance(positions, Array)
        self.clean = self.recorder = None
        root.bind("<F9>", self.toggle_recording)
        self.dual = tk.BooleanVar(value=self.upright)
        self.meeting = None
        self.guide = False
        root.bind("<F3>", self.toggle_dual)
        root.bind("<Escape>", self.escape)
        root.bind("<F11>", self.toggle_clean)
        root.bind("<F1>", lambda _: self.set_mode("全景"))
        root.bind("<F2>", lambda _: self.set_mode("自动跟随"))
        self.engine = self.finished = None
        self.events = events
        self.native_path = native_path
        self.channels, self.positions, self.audio_only = channels, positions, audio_only
        if events:
            root.bind("<KeyPress>", self.mark_truth)
        self.presenter = Presentation(Screen() if self.upright else None)
        self.choices, self.points = [], []
        self.presented = self.last_video = self.last_audio = 0
        self.image = None
        self.closing = False
        self.camera = tk.StringVar()
        self.rotate = tk.BooleanVar(value=True)
        self.gate = tk.BooleanVar(value=False)
        self.provisional = tk.BooleanVar(value=self.upright)
        self.mode = tk.StringVar(value="全景")
        self.manual = tk.StringVar()
        self.channel = tk.StringVar(value="CH0")
        self.footer = tk.StringVar(value="选择摄像头后启动采集。Esc 停止。")
        self.audio_text = tk.StringVar(value="麦阵 · 待启动")
        self.video_text = tk.StringVar(value="摄像头 · 待启动")
        self.direction = tk.StringVar(value="声源角度 · —")
        self.timing = tk.StringVar(value="A/V 时间戳差 · —")
        self.cal_text = tk.StringVar(value="待标定 · 0 个新采样点")
        self.build()
        self.refresh_devices()
        self.tick()

    def set_mode(self, mode):
        self.guide = False
        self.mode.set(mode)

    def toggle_dual(self, _event=None):
        if _event is not None:
            self.dual.set(not self.dual.get())
        if self.dual.get() and self.mode.get() == "全景":
            self.set_mode("自动跟随")

    def meeting_panel(self):
        if self.meeting is None:
            from .meeting_ui import MeetingPanel
            self.meeting = MeetingPanel(self)
        self.meeting.show()

    def escape(self, _event):
        if self.clean:
            self.toggle_clean()
        else:
            self.stop()

    def toggle_recording(self, _event=None):
        if self.recorder:
            self.finish_recording()
            return
        e = self.engine
        if (not e or not e.video or not e.audio or time.monotonic()-e.video.time > .5
                or time.monotonic()-e.audio.direction.timestamp > .5):
            self.footer.set("请等待摄像头和麦阵同时正常出图、出声。")
            return
        try:
            self.recorder = Recorder(ROOT/"results/recordings")
        except (ImportError, OSError, RuntimeError) as exc:
            self.footer.set(f"录像初始化失败 · {exc}")
            return
        e.recorder = self.recorder
        self.rec_btn.configure(text="●  停止录像  F9")
        self.footer.set("正在录制干净画面和 CH0 音频 · F9 停止并保存。")
        self.indicator()

    def indicator(self):
        if self.clean:
            if self.recorder and self.recorder.end is None:
                self.dot.place(x=16, y=16)
            else:
                self.dot.place_forget()

    def finish_recording(self):
        if self.recorder:
            if self.engine:
                self.engine.recorder = None
            self.recorder.stop()
            self.indicator()
            self.rec_btn.configure(text="正在保存…", state="disabled")
            self.footer.set("正在合成音视频，请等待保存完成。")

    def toggle_clean(self, _event=None):
        if self.clean:
            self.clean.destroy()
            self.clean = None
            return
        if self.audio_only or self.guide or not self.engine or not self.engine.video:
            self.footer.set("启动视频并结束标定后，按 F11 进入纯画面。")
            return
        screen = self.clean = tk.Toplevel(self.root, bg="black")
        screen.attributes("-fullscreen", True)
        screen.protocol("WM_DELETE_WINDOW", self.toggle_clean)
        screen.bind("<Escape>", self.escape)
        screen.bind("<F11>", self.toggle_clean)
        screen.bind("<F9>", self.toggle_recording)
        screen.bind("<F3>", self.toggle_dual)
        screen.bind("<F1>", lambda _: self.set_mode("全景"))
        screen.bind("<F2>", lambda _: self.set_mode("自动跟随"))
        screen.bind("<Double-Button-1>", self.toggle_clean)
        self.output = tk.Label(screen, bg="black", borderwidth=0, cursor="none")
        self.output.pack(fill="both", expand=True)
        self.dot = tk.Label(screen, text="● REC", bg="#171719", fg="#ff625d",
                            font=("Consolas", 12, "bold"))
        self.indicator()
        screen.focus_set()


    def build(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=INK, font=("Microsoft YaHei UI", 10))
        style.configure("TButton", background="#303844", foreground=INK, padding=(9, 5))
        style.map("TButton", background=[("active", "#404e60")], foreground=[("disabled", MUTED)])
        style.configure("Start.TButton", background=AMBER, foreground="#241909")
        style.map("Start.TButton", background=[("active", "#ffd594"), ("disabled", "#303844")])
        style.configure("TCombobox", foreground=INK, fieldbackground=PANEL, background=PANEL)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", INK)])
        style.configure("TCheckbutton", indicatorcolor=PANEL)
        style.map("TCheckbutton", indicatorcolor=[("selected", AMBER)], background=[("active", PANEL)])

        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=18, pady=(12, 8))
        tk.Label(head, text="智能视频会议终端", font=("Microsoft YaHei UI", 19, "bold"),
                 fg=INK, bg=BG).pack(side="left")
        tk.Label(head, text="MIEC  /  AV04" if self.upright else "EE401FZ", font=("Consolas", 12), fg=MUTED, bg=BG).pack(side="right")

        if not self.audio_only:
            self.room_btn = ttk.Button(head, text="局域网会议", command=self.meeting_panel)
            self.room_btn.pack(side="right", padx=12)
            ttk.Checkbutton(head, text="双画面  F3", variable=self.dual,
                            command=self.toggle_dual).pack(side="right", padx=4)
        bar = ttk.Frame(self.root)
        bar.pack(fill="x", padx=18, pady=(0, 10))
        self.cam_box = ttk.Combobox(bar, textvariable=self.camera, state="readonly", width=23)
        self.cam_box.pack(side="left")
        self.refresh_btn = ttk.Button(bar, text="刷新设备", command=self.refresh_devices)
        self.refresh_btn.pack(side="left", padx=(5, 9))
        self.rot_check = ttk.Checkbutton(bar, text="旋转 180°", variable=self.rotate, command=self.reload_cal)
        self.rot_check.pack(side="left")
        self.gate_check = ttk.Checkbutton(bar, text="语音门控", variable=self.gate)
        self.gate_check.pack(side="left", padx=(9, 0))
        self.stop_btn = ttk.Button(bar, text="停止", command=self.stop, state="disabled")
        self.stop_btn.pack(side="right")
        self.start_btn = ttk.Button(bar, text="启动采集", command=self.start, style="Start.TButton")
        self.start_btn.pack(side="right", padx=6)
        self.rec_btn = ttk.Button(bar, text="录像  F9", command=self.toggle_recording)
        if not self.audio_only:
            self.rec_btn.pack(side="right", padx=4)
        self.cam_box.bind("<<ComboboxSelected>>", lambda _event: self.reload_cal())

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=18)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        controls = ttk.Frame(body)
        controls.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(controls, text="镜头").pack(side="left", padx=(0, 7))
        ttk.Combobox(controls, textvariable=self.mode, values=list(MODES), state="readonly",
                     width=10).pack(side="left")
        self.track_box = ttk.Combobox(controls, textvariable=self.manual, state="readonly", width=8)
        self.track_box.pack(side="left", padx=7)
        ttk.Checkbutton(controls, text="未标定时用嘴部活动" if self.upright else "试用未标定自动跟随",
                        variable=self.provisional).pack(side="left")
        ttk.Button(controls, text="纯画面  F11", command=self.toggle_clean).pack(side="right")
        if self.upright:
            ttk.Button(controls, text="五点向导", command=self.toggle_guide).pack(side="right", padx=6)


        self.preview = tk.Canvas(body, bg="#0b0e12", highlightthickness=0, width=310)
        self.preview.grid(row=1, column=0, sticky="nsew")
        sidebar = ttk.Frame(body)
        sidebar.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(15, 0))
        for var in (self.video_text, self.audio_text, self.direction, self.timing):
            ttk.Label(sidebar, textvariable=var, wraplength=266).pack(anchor="w", pady=(2, 3))

        self.levels = tk.Canvas(sidebar, width=266, height=126, bg=PANEL, highlightthickness=0)
        self.levels.pack(fill="x", pady=(5, 4))
        self.levels_draw(np.zeros((2048, 8)))

        spectrum_controls = ttk.Frame(sidebar)
        spectrum_controls.pack(fill="x", pady=(3, 2))
        ttk.Label(spectrum_controls, text="时域与频谱").pack(side="left")
        ttk.Combobox(spectrum_controls, textvariable=self.channel, values=[f"CH{i}" for i in range(6)],
                     width=6, state="readonly").pack(side="right")
        self.scope = tk.Canvas(sidebar, width=266, height=115, bg=PANEL, highlightthickness=0)
        self.scope.pack(fill="x")
        ttk.Label(sidebar, text="视听标定", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", pady=(12, 2))
        ttk.Label(sidebar, textvariable=self.cal_text, wraplength=266).pack(anchor="w")
        actions = ttk.Frame(sidebar)
        actions.pack(fill="x", pady=(4, 0))
        ttk.Button(actions, text="采点", command=self.sample).pack(side="left")
        ttk.Button(actions, text="拟合保存", command=self.fit).pack(side="left", padx=5)
        ttk.Button(actions, text="清空新点", command=self.clear_points).pack(side="left")
        ttk.Label(self.root, textvariable=self.footer, wraplength=780).pack(fill="x", padx=18, pady=(6, 9))

    @property
    def cal_path(self):
        import hashlib

        layout = vars(self.positions) if self.upright else self.positions
        identity = json.dumps([self.camera.get(), list(self.channels), layout], sort_keys=True)
        identifier = hashlib.sha256(identity.encode()).hexdigest()[:12]
        return ROOT / "config" / f"calibration_{identifier}_{int(self.rotate.get())}.local.json"

    def refresh_devices(self):
        try:
            self.choices = camera_choices()
            labels = [label for _, label in self.choices]
            self.cam_box.configure(values=labels)
            if self.camera.get() not in labels:
                self.camera.set("USB Camera" if "USB Camera" in labels else
                                (labels[0] if len(labels) == 1 else ""))
            self.reload_cal()
        except Exception as error:
            self.footer.set(f"设备列表读取失败 · {error}")

    def reload_cal(self):
        self.points.clear()
        self.guide = False
        try:
            self.presenter.calibration = (Screen.load(self.cal_path) if self.upright
                                          else load_calibration(self.cal_path, self.rotate.get()))
        except (KeyError, OSError, ValueError) as error:
            self.presenter.calibration = Screen() if self.upright else Calibration()
            self.footer.set(f"标定文件读取失败 · {error}")
        self.cal_status()

    def cal_status(self):
        label = "已标定" if self.presenter.calibration.measured else "待标定"
        if self.upright:
            label = "横向已拟合" if self.presenter.calibration.measured else "左右待标定"
        self.cal_text.set(f"{label} · {len(self.points)} 个新采样点")

    def clear_points(self):
        self.guide = False
        self.points.clear()
        self.cal_status()

    def start(self):
        source = next((value for value, label in self.choices if label == self.camera.get()), None)
        if self.engine is not None or (source is None and not self.audio_only):
            self.footer.set("请选择摄像头。")
            return
        self.engine = Engine(source, self.rotate.get(), channels=self.channels, positions=self.positions,
                             use_gate=self.gate.get(), native_path=self.native_path, video_enabled=not self.audio_only)
        self.presenter.reset_timing()
        self.last_video = self.last_audio = 0
        self.manual.set("")
        self.engine.start()
        for widget in (self.start_btn, self.cam_box, self.rot_check, self.gate_check, self.refresh_btn):
            widget.state(["disabled"])
        self.stop_btn.state(["!disabled"])
        self.footer.set("试验记录开启 · 发言开始时按对应的数字 ID。" if self.events
                        else "F1 全景    F2 自动跟随    F3 双画面    F9 录像    F11 纯画面    Esc 返回或停止")

    def log(self, event):
        if self.events:
            self.events.write(json.dumps(event, ensure_ascii=False) + "\n")
            self.events.flush()

    def mark_truth(self, event):
        video = self.engine.video if self.engine else None
        if self.mode.get() != "自动跟随" or video is None or event.char not in "123456789" or not event.char:
            return
        track_id = int(event.char)
        now = time.monotonic()
        if any(t.id == track_id and now-t.timestamp < .3 for t in video.tracks):
            self.log({"event": "truth", "time": now, "id": track_id})
            self.footer.set(f"已标记当前发言者 #{track_id}。")

    def stop(self):
        if self.meeting:
            self.meeting.stop()
        self.finish_recording()
        self.guide = False
        if self.clean:
            self.toggle_clean()
        if self.engine is not None:
            self.engine.stop()
            self.stop_btn.state(["disabled"])

    def close(self):
        self.closing = True
        self.stop()

    def toggle_guide(self):
        if self.guide:
            self.clear_points()
            self.footer.set("已取消向导，保留之前保存的标定。")
            return
        if not self.engine or not self.engine.video:
            self.footer.set("请先启动视频采集。")
            return
        self.clear_points()
        self.mode.set("全景")
        self.presenter.reset_timing()
        self.guide = True
        self.ready_since = None
        self.footer.set("仅一人入镜，将脸移到竖线处，持续说话，成功后竖线会移动。再次点五点向导可取消。")

    def guide_step(self, video, px, width, top, height):
        if self.mode.get() != "全景":
            self.guide = False
            return
        target = (.18, .34, .5, .66, .82)[len(self.points)]
        visible = [t for t in video.tracks if video.time-t.timestamp < .2]
        ready = len(visible) == 1 and abs(visible[0].center-target) < .048
        if not ready:
            self.ready_since = None
        elif self.ready_since is None:
            self.ready_since = video.time
        color = "#65efbc" if ready else AMBER
        cx = px+target*width
        self.preview.create_line(cx, top, cx, top+height, fill=color, width=3, dash=(8, 6))
        tip = "请连续讲话" if ready else "单人对齐竖线"
        self.preview.create_text(cx, top+height-28, text=f"{len(self.points)+1}/5  {tip}", fill=color,
                                 font=("Microsoft YaHei UI", 12, "bold"))
        if ready and video.time-self.ready_since > 1.1:
            self.sample()
            if len(self.points) == 5:
                self.fit()

    def sample(self):
        video = self.engine.video if self.engine is not None else None
        if video is None or time.monotonic()-video.time > .5:
            self.footer.set("采点需要实时预览。")
            return
        tracks = [track for track in video.tracks if video.time-track.timestamp < .2]
        if self.upright:
            values = [s.direction.uv for s in self.engine.audio_history.copy()
                      if s.direction.uv is not None and abs(video.time-s.direction.timestamp) < 1.]
            if len(tracks) != 1 or len(values) < 4:
                self.footer.set("需要一张脸和连续清晰的语音，靠近些，保持位置再说几句。")
                return
            values = np.asarray(values)
            close = np.linalg.norm(values[:, None]-values[None, :], axis=2) < .14
            group = values[close[close.sum(axis=1).argmax()]]
            center = np.median(group, axis=0)
            if len(group) < max(4, len(values)*.55):
                self.footer.set("声音方向分散，请保持位置并减少其他人声。")
                return
            x = float(tracks[0].center)
            if self.guide and (self.ready_since is None or video.time-self.ready_since <= 1.1):
                return
            if any(abs(x-s[2]) < .055 for s in self.points):
                self.footer.set("请移动到新的横向位置。")
                return
            self.points.append([*center.tolist(), x])
            self.cal_status()
            self.footer.set(f"已采集 {len(self.points)} 处 · 横向位置 {x:.0%}。")
            if self.guide:
                self.ready_since = None
            return
        angles = [sample.direction.angle for sample in self.engine.audio_history.copy()
                  if sample.direction.angle is not None and sample.direction.confidence >= .23
                  and abs(video.time-sample.direction.timestamp) <= .5]
        if len(tracks) != 1 or len(angles) < 4:
            self.footer.set("同屏保留一人，持续说话，等到角度稳定后采点。")
            return
        angle = float(np.median(angles))
        if abs(angle) >= 85 or np.ptp(angles) > 12 or any(abs(angle-a) < 3 for a, _ in self.points):
            self.footer.set("角度不稳定或过于接近已有点。换位置后继续说话再采点。")
            return
        self.points.append((angle, tracks[0].center))
        self.cal_status()
        self.footer.set(f"已采点 · {angle:+.0f}° · 横向位置 {tracks[0].center:.0%}。建议覆盖画面左右两侧。")

    def fit(self):
        self.guide = False
        if self.upright:
            try:
                model = Screen.save(self.cal_path, self.points)
                self.presenter.calibration = model
                self.presenter.reset_timing()
                self.cal_status()
                self.mode.set("自动跟随")
                self.footer.set(f"横向映射已保存 · 留一验证最大偏差为画宽的 {model.error:.1%}。")
            except (ValueError, OSError) as error:
                self.footer.set(f"未保存 · {error}。之前的标定保持不变。")
            return
        try:
            self.presenter.calibration = save_calibration(self.cal_path, self.points, self.rotate.get())
            self.presenter.reset_timing()
            self.cal_status()
            self.footer.set("标定已保存。可切换至自动跟随检查效果。")
        except (OSError, ValueError) as error:
            self.footer.set("至少需要四个不同角度，画面位置须随角度单调变化。" if isinstance(error, ValueError)
                            else f"标定保存失败 · {error}")

    def levels_draw(self, samples):
        self.levels.delete("all")
        width = max(266, self.levels.winfo_width())
        norm = np.sqrt(np.mean(samples**2, axis=0))
        indices = np.linspace(0, len(samples)-1, 52).astype(int)
        wave_x = np.linspace(115, width-65, len(indices))
        for ch in range(6):
            y = 12 + ch*20
            db = 20*math.log10(max(1e-6, norm[ch]))
            self.levels.create_text(9, y, text=f"CH{ch}", anchor="w", fill=MUTED, font=("Consolas", 10))
            self.levels.create_rectangle(45, y-3, 106, y+3, fill="#36404d", width=0)
            if ch in self.channels:
                amplitude = np.clip((db+60)/60, 0, 1)
                self.levels.create_rectangle(45, y-3, 45+61*amplitude, y+3, fill=AMBER, width=0)
                waveform = samples[indices, ch]
                scale = max(.02, float(np.max(np.abs(waveform))))
                self.levels.create_line(*[(x, y-6*v/scale) for x, v in zip(wave_x, waveform)],
                                        fill="#9cc7dd")
            label = "已屏蔽" if ch not in self.channels else f"{max(-60, db):.0f} dBFS"
            self.levels.create_text(width-8, y, text=label, anchor="e", fill=MUTED, font=("Microsoft YaHei UI", 8))

    def scope_draw(self, samples):
        self.scope.delete("all")
        width = max(264, self.scope.winfo_width())
        selection = samples[:, int(self.channel.get()[-1])]
        indices = np.linspace(0, len(selection)-1, 180).astype(int)
        scale = max(.02, float(np.max(abs(selection))))
        amp = np.abs(np.fft.rfft(selection*np.hanning(len(selection))))[:257]
        db = np.clip(20*np.log10(np.maximum(amp/512, 1e-6)), -80, 0)
        for baseline in (25, 56, 101):
            self.scope.create_line(7, baseline, width-7, baseline, fill="#424c58")
        self.scope.create_line(*[(x, 25-19*v/scale) for x, v in
            zip(np.linspace(7, width-7, len(indices)), selection[indices])], fill=AMBER)
        self.scope.create_line(*[(x, 101-40*(v+80)/80) for x, v in
            zip(np.linspace(7, width-7, len(db)), db)], fill="#9cc7dd")
        for x, label in [(7, "0"), (width/2-8, "3 kHz"), (width-41, "6 kHz")]:
            self.scope.create_text(x, 108, text=label, anchor="w", fill=MUTED, font=("Consolas", 8))

    def draw(self, video, audio):
        self.presenter.mode = MODES[self.mode.get()]
        self.presenter.allow_provisional = self.provisional.get()
        selected = self.manual.get()
        self.presenter.manual_id = int(selected[1:]) if selected else None
        x, y, w, h = self.presenter.update(video, audio)
        split = self.dual.get() and self.presenter.mode != "wide" and not self.guide
        if split:
            focus = next((t for t in video.tracks if t.id == self.presenter.target
                          and video.time-t.timestamp <= .28), None)
            programme, wide = dual_view(video.frame, focus)
        else:
            programme = video.frame[y:y+h, x:x+w]
        if self.meeting and self.meeting.server:
            self.meeting.server.video(programme)
        self.log({"event": "frame", "dual": split, "time": video.time, "mode": self.presenter.mode,
                  "calibrated": self.presenter.calibration.measured, "target": self.presenter.target,
                  "skew_ms": self.presenter.skew_ms, "crop": [int(v) for v in (x, y, w, h)]})
        if self.recorder and self.recorder.end is None:
            self.recorder.submit("video", video.time, programme)
        canvas = self.output if self.clean else self.preview
        cw, ch = max(2, canvas.winfo_width()), max(2, canvas.winfo_height())
        oh, ow = programme.shape[:2]
        ratio = min(cw/ow, ch/oh)
        pw, ph = max(1, round(ow*ratio)), max(1, round(oh*ratio))
        frame = cv2.resize(programme, (pw, ph), interpolation=cv2.INTER_LINEAR)
        self.image = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        if self.clean:
            self.output.configure(image=self.image)
            self.presented += 1
            return
        self.preview.delete("all")
        self.preview.create_image(cw/2, ch/2, image=self.image)
        ox, oy = (cw-pw)/2-x*ratio, (ch-ph)/2-y*ratio
        height, width = video.frame.shape[:2]
        if split:
            left, top, ww, wh = wide
            ox, oy = (cw-pw)/2+left*ratio, (ch-ph)/2+top*ratio
            right = (cw-pw)/2+872*ratio
            label = f"特写  #{focus.id}" if focus else "等待发言人"
            for start, text, color in [(ox, "全景", INK), (right, label, AMBER)]:
                self.preview.create_text(start, oy-7, text=text, anchor="sw", fill=color,
                                         font=("Microsoft YaHei UI", 11, "bold"))
            ratio *= ww/width
        ids = []
        for track in video.tracks:
            if video.time-track.timestamp > .28:
                continue
            ids.append(f"#{track.id}")
            bx, by, bw, bh = track.box
            x0, x1 = (ox+bx*width*ratio, ox+(bx+bw)*width*ratio)
            y0, y1 = (oy+by*height*ratio, oy+(by+bh)*height*ratio)
            if x0 < (cw-pw)/2 or y0 < (ch-ph)/2 or x1 > (cw+pw)/2 or y1 > (ch+ph)/2:
                continue
            color = AMBER if track.id == self.presenter.target else "#c7dce6"
            self.preview.create_rectangle(x0, y0, x1, y1, outline=color, width=2)
            self.preview.create_text(x0+3, y0+3, text=f"#{track.id}", fill=color, anchor="nw")
        if self.track_box.cget("values") != tuple(ids):
            self.track_box.configure(values=ids)
            if self.manual.get() not in ids:
                self.manual.set(ids[0] if ids else "")
        if self.guide and len(self.points) >= 5:
            self.fit()
        if self.guide:
            self.guide_step(video, (cw-pw)/2, pw, (ch-ph)/2, ph)
        if self.upright and self.presenter.calibration.measured and audio and audio.direction.uv is not None:
            model = self.presenter.calibration
            projected = model.x(horizontal(audio.direction.uv, model.axis))
            if projected is not None and abs(video.time-audio.direction.timestamp) < .2:
                col = ox+projected*width*ratio
                if (cw-pw)/2 <= col <= (cw+pw)/2:
                    base = oy+height*ratio-4 if split else (ch+ph)/2-4
                    self.preview.create_polygon(col-8,base, col+8,base, col,base-12, fill=AMBER)
        self.preview.create_text(12, 12, text=self.presenter.reason, fill=INK, anchor="nw",
                                 font=("Microsoft YaHei UI", 11, "bold"))
        self.presented += 1

    def tick(self):
        engine = self.engine
        if engine is not None:
            now = time.monotonic()
            audio, video = engine.audio, engine.video
            if video is not None and now-video.time < 1:
                if video.time != self.last_video:
                    self.draw(video, engine.audio_near(video.time))
                    self.last_video = video.time
                shape = video.frame.shape
                self.video_text.set(f"摄像头 · {shape[1]}×{shape[0]} · {video.fps:.1f} FPS")
            else:
                if self.clean:
                    self.toggle_clean()
                self.preview.delete("all")
                self.preview.create_text(max(1, self.preview.winfo_width())/2,
                                         max(1, self.preview.winfo_height())/2,
                                         text="音频独立调试" if self.audio_only else "等待视频", fill=MUTED)
                self.video_text.set(f"摄像头 · {engine.video_state}")
            if audio is not None and now-audio.direction.timestamp < .7:
                d = audio.direction
                if d.timestamp != self.last_audio:
                    x = audio.pcm.astype(float)/32768
                    if self.upright:
                        x = bandpass(x)
                    self.levels_draw(x)
                    self.scope_draw(x)
                    self.last_audio = d.timestamp
                self.audio_text.set("MA-USB8 · 48 kHz · 8ch · PCM16")
                if self.upright:
                    model = self.presenter.calibration
                    label = "等待清晰语音"
                    if d.uv is not None:
                        label = (f"水平角 {horizontal(d.uv, model.axis):+.0f}°" if model.measured else
                                 (f"水平角 {d.angle:+.0f}°" if self.positions.mapping else "检测到声源"))
                    self.direction.set(f"{label} · 可靠度 {d.confidence:.0%}")
                else:
                    self.direction.set("声源角度 · —" if d.angle is None else
                                       f"声源角度 · {d.angle:+.0f}° · 置信 {d.confidence:.0%}")
            else:
                self.audio_text.set(f"麦阵 · {engine.audio_state}")
                self.direction.set("声源角度 · —")
                if self.last_audio:
                    empty = np.zeros((2048, 8))
                    self.levels_draw(empty)
                    self.scope_draw(empty)
                    self.last_audio = 0
            skew = self.presenter.skew_ms
            self.timing.set(f"A/V 时间戳差 · {abs(skew):.0f} ms" if skew is not None else "A/V 时间戳差 · —")
            if self.recorder and self.recorder.end is None and (
                    video is None or now-video.time > 1 or audio is None or now-audio.direction.timestamp > 1):
                self.finish_recording()
            if not engine.active():
                if self.meeting:
                    self.meeting.stop()
                self.finish_recording()
                self.finished, self.engine = engine, None
                self.stop_btn.state(["disabled"])
                for widget in (self.start_btn, self.cam_box, self.rot_check, self.gate_check, self.refresh_btn):
                    widget.state(["!disabled"])
                self.preview.delete("all")
                self.footer.set(f"采集已结束 · 音频 {engine.audio_state} · 视频 {engine.video_state}")
        if self.recorder and self.recorder.done.is_set():
            recording = self.recorder
            if self.engine:
                self.engine.recorder = None
            self.recorder = None
            self.indicator()
            self.rec_btn.configure(text="录像  F9", state="normal")
            if recording.error:
                self.footer.set(f"录像失败 · {recording.error} · {recording.folder.name}")
                if self.clean:
                    self.toggle_clean()
            else:
                self.footer.set(f"已保存 · {recording.path.relative_to(ROOT)} · 队列丢包 {recording.drops}")
        if self.closing and self.engine is None and not self.recorder:
            self.root.destroy()
            return
        self.root.after(30, self.tick)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", type=Path, help="Open and test the real GUI, then save numeric evidence")
    parser.add_argument("--events", type=Path, help="Save frame decisions and operator speaker labels (keys 1–9)")
    parser.add_argument("--native", type=Path, help="CMake-built ee401_srp shared library")
    parser.add_argument("--channels", type=parse_channels, default=DEFAULT_CHANNELS)
    parser.add_argument("--geometry", type=Path, help="AV04 profile or legacy six [x_m,y_m] positions")
    parser.add_argument("--legacy", action="store_true", help="Horizontal table array")
    parser.add_argument("--showcase", action="store_true", help="Start USB Camera in auto mode")
    parser.add_argument("--audio-only", action="store_true", help="Run microphone diagnostics without a camera")
    parser.add_argument("--gate", action="store_true", help="Enable the trained speech gate on startup")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    cv2.setNumThreads(2)
    root = tk.Tk()
    events = None
    if args.events:
        args.events.parent.mkdir(parents=True, exist_ok=True)
        events = args.events.open("x", encoding="utf-8")
    try:
        positions = read_layout(args.geometry)
        if positions is None and not args.legacy:
            positions = Array.load()
        if isinstance(positions, Array) and len(args.channels) < 4:
            parser.error("AV04 requires at least four distinct channels")
        app = Console(root, events, args.native, args.channels, positions, args.audio_only)
        if args.showcase:
            app.mode.set("自动跟随")
            if sum(label == "USB Camera" for _, label in app.choices) == 1:
                root.after(300, app.start)
            else:
                app.footer.set("未找到唯一的 USB Camera，请选择摄像头后启动。")
        app.gate.set(args.gate)
        if args.smoke:
            root.after(300, app.start)
            root.after(6500, app.stop)
            root.after(7000, app.close)
        root.mainloop()
    finally:
        if events:
            events.close()
    if args.smoke:
        engine = app.finished
        report = {"frames_presented_to_tk": app.presented, "released": bool(engine and engine.join()),
                  "selected": app.camera.get(), **(engine.metrics() if engine else {})}
        args.smoke.parent.mkdir(parents=True, exist_ok=True)
        args.smoke.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        preview_ok = args.audio_only or app.presented >= 20
        return 0 if report["released"] and preview_ok and engine.audio_windows else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
