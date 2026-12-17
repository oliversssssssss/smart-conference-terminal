"""Exercise the real Tk code with synthetic frames only, no hardware access."""
from collections import deque
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from conference.av04 import Array
from conference.core import Direction, Track
from conference.gui import Console, ROOT
from conference.runtime import Video, Audio


def run(tmp):
    root = tk.Tk()
    root.withdraw()
    with patch("conference.gui.camera_choices", return_value=[(0, "USB Camera")]), patch("conference.gui.ROOT", tmp):
        app = Console(root, positions=Array.load())
        assert not app.presenter.calibration.measured
        app.preview.configure(width=640,height=360)
        fake = SimpleNamespace(video=None, audio_history=deque(), stop=lambda:None)
        app.engine = fake
        frame = np.zeros((360,640,3), np.uint8)
        for i,x in enumerate((.18,.34,.5,.66,.82)):
            t = time.monotonic()
            uv = (x-.5)/np.hypot(.68,x-.5)
            fake.video = Video(frame,(Track(1,(x-.06,.2,.12,.21),t),),t,30.)
            fake.audio_history.clear()
            for n in range(8):
                fake.audio_history.append(Audio(Direction(None,.9,15,t-.06*n,uv=(0.,uv)),
                                                np.zeros((2048,8), np.int16)))
            if not i:
                app.toggle_guide()
            app.ready_since = t-1.2
            app.draw(fake.video, fake.audio_history[0])
        assert app.cal_path.is_file() and app.presenter.calibration.measured
        assert app.mode.get() == "自动跟随"
        for n in range(16):
            stamp = t+.06*(n+1)
            video = Video(frame,(Track(2,(.76,.2,.12,.21),stamp),),stamp,30.)
            audio = Audio(Direction(None,.91,15,stamp,uv=(0.,uv)),np.zeros((2048,8),np.int16))
            app.draw(video, audio)
        assert app.presenter.target == 2
        assert app.dual.get()
        sent = []
        app.meeting = SimpleNamespace(server=SimpleNamespace(video=sent.append), stop=lambda:None)
        app.draw(video, audio)
        assert sent[-1].shape == (720,1280,3)
        app.toggle_dual(True)
        app.draw(video, audio)
        assert sent[-1].shape[0] < 360
        app.toggle_dual(True)
        app.toggle_clean()
        app.clean.withdraw()
        app.draw(video, audio)
        assert app.output.cget("image") and sent[-1].shape == (720,1280,3)
        app.escape(None)
        assert app.clean is None
        app.set_mode("全景")
        app.draw(video, audio)
        assert app.presenter.target is None
        app.stop()
        root.destroy()
    return dict(simulation=True, presented=app.presented, guided_points=len(app.points),
                dual_switch=True, network_feed=True, screen_saved=True, fullscreen_render=True, auto_lock=True, return_wide=True)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        report = run(Path(tmp))
    print(report)
    folder = ROOT/"results/av04"
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"gui_offline.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
