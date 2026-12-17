"""Screen fitting, mouth motion and multi-window voting for the upright terminal."""
from collections import deque
from dataclasses import dataclass
from pathlib import Path
import json
import math

import cv2
import numpy as np

from .av04 import horizontal


@dataclass(frozen=True)
class Screen:
    axis: tuple = ()
    slope: float = 0.
    intercept: float = .5
    error: float = 0.

    @property
    def measured(self):
        return bool(self.axis)

    @staticmethod
    def _fit(data):
        # Ring starting index and handedness need not be known if PCM follows
        # a circular permutation. Fit only the observable horizontal axis.
        uv, x = data[:, :2], data[:, 2]
        tangent = uv/np.sqrt(1.-(uv*uv).sum(axis=1, keepdims=True))
        axis = (x-x.mean()) @ tangent
        norm = np.linalg.norm(axis)
        if norm < .01:
            raise ValueError("声源变化不足")
        axis /= norm
        a = tangent @ axis
        if np.ptp(a) < .22 or np.any(np.diff(a) <= .015):
            raise ValueError("声源与人脸的移动不一致")
        slope, offset = np.polyfit(a, x, 1)
        if not .2 <= slope <= 2.5 or not .25 <= offset <= .75:
            raise ValueError("画面比例或中心异常")
        return tuple(axis.tolist()), float(slope), float(offset)

    @classmethod
    def fit(cls, samples):
        data = np.asarray(samples, dtype=float)
        if (data.ndim != 2 or data.shape[1] != 3 or len(data) < 5 or not np.isfinite(data).all()
                or np.any(np.sum(data[:, :2]**2, axis=1) > .96**2+1e-8)
                or np.any((data[:, 2]<0) | (data[:, 2]>1))):
            raise ValueError("需要至少五处有效声画采样点")
        data = data[data[:, 2].argsort()]
        if np.ptp(data[:, 2]) < .45 or np.min(np.diff(data[:, 2])) < .055:
            raise ValueError("位置分布太窄，请覆盖画面左右")
        params = cls._fit(data)
        errors = []
        for k, (u, v, x) in enumerate(data):
            axis, slope, offset = cls._fit(np.delete(data, k, axis=0))
            predicted = offset+slope*np.dot(axis, [u,v])/math.sqrt(1-u*u-v*v)
            errors.append(abs(predicted-x))
        if max(errors) > .115:
            raise ValueError("留一验证偏差较大，请减少反射后重新采点")
        return cls(*params, float(max(errors)))

    def x(self, angle):
        x = self.intercept+self.slope*math.tan(math.radians(angle))
        return x if 0 <= x <= 1 else None

    @classmethod
    def load(cls, path):
        path = Path(path)
        return cls.fit(json.loads(path.read_text(encoding="utf8"))["uvx"]) if path.exists() else cls()

    @classmethod
    def save(cls, path, samples):
        model = cls.fit(samples)
        path = Path(path)
        path.parent.mkdir(exist_ok=True, parents=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"uvx": samples, "max_loo_error": model.error}, indent=2), encoding="utf8")
        temp.replace(path)
        return model


class MouthMotion:
    """Residual lip motion relative to the upper face. No identity or images on disk."""
    def __init__(self):
        self.previous = {}

    def measure(self, gray, track, lips):
        x, y, w, h = track.box
        height, width = gray.shape
        if w*width < 36 or h*height < 42:
            return 0.
        patch = cv2.getRectSubPix(gray, (round(w*width), round(h*height)),
                                  (float((x+w/2)*width), float((y+h/2)*height)))
        patch = cv2.resize(patch, (72, 88))
        old = self.previous.get(track.id)
        value = 0.
        if old and 0 < track.timestamp-old[0] < .22:
            flow = cv2.calcOpticalFlowFarneback(old[1], patch, None, .5, 2, 13, 2, 5, 1.1, 0)
            cx, cy = np.rint([(lips[0]-x)*72/w, (lips[1]-y)*88/h]).astype(int)
            if 16 <= cx <= 56 and 48 <= cy <= 79:
                ref = flow[26:47, 12:60]
                translation = np.median(ref, axis=(0,1))
                motion = np.linalg.norm(flow-translation, axis=2)
                upper = np.median(motion[26:47, 12:60])
                cheeks = np.median(motion[cy-8:cy+9, [7, 11, 60, 64]])
                mouth = np.percentile(motion[cy-8:cy+9, cx-13:cx+14], 70)
                if np.linalg.norm(translation) < 6 and upper < 1.8:
                    value = np.clip((mouth-1.15*max(upper, cheeks)-.11)/1.2, 0., 1.)
            value = .58*old[2]+.42*value
        self.previous[track.id] = track.timestamp, patch, float(value)
        return float(value)

    def update(self, frame, tracks, detections):
        from dataclasses import replace
        from .core import overlap
        self.previous = {t.id: self.previous[t.id] for t in tracks if t.id in self.previous}
        if not detections or not tracks:
            return tracks
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        result = []
        latest = max(q.timestamp for q in tracks)
        for t in tracks:
            box, lips = max(detections, key=lambda item: overlap(item[0], t.box))
            if t.timestamp == latest and overlap(box, t.box) > .3:
                t = replace(t, motion=self.measure(gray, t, lips))
            result.append(t)
        return result


class Votes:
    """One vote per distinct audio window. Never promote a lone impulse to a cut."""
    def __init__(self):
        self.history = deque(maxlen=12)
        self.last = -math.inf

    def select(self, d, tracks, now, calibration):
        if d and d.timestamp > self.last and abs(d.timestamp-now) <= .2:
            self.last = d.timestamp
            choice = None
            if d.uv is not None or (d.pairs and d.speech >= .55):
                x = (calibration.x(horizontal(d.uv, calibration.axis))
                     if calibration.measured and d.uv is not None else None)
                if calibration.measured and x is not None:
                    near = sorted((abs(t.center-x), t.id) for t in tracks)
                    if near and near[0][0] <= .16 and (len(near)==1 or near[1][0]-near[0][0] >= .06):
                        choice = near[0][1]
                elif not calibration.measured or d.uv is None:
                    lips = sorted(((t.motion, t.id) for t in tracks), reverse=True)
                    if lips and lips[0][0] >= (.10 if d.uv is not None else .20) and (len(lips)==1 or lips[0][0]-lips[1][0] >= .065):
                        choice = lips[0][1]
            self.history.append((d.timestamp, choice))
        ids = {t.id for t in tracks}
        valid = [c for stamp,c in self.history if now-stamp <= .48 and c in ids]
        if not valid:
            return None
        counts = sorted(((valid.count(i), i) for i in set(valid)), reverse=True)
        n, target = counts[0]
        fresh = any(c == target and now-stamp < .24 for stamp,c in self.history)
        return target if fresh and n >= 3 and n/len(valid) >= .67 else None
