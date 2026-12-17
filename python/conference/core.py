"""Timestamped audio localization, face tracking and speaker selection."""
from dataclasses import dataclass
from itertools import combinations
import math
import time

import numpy as np
from scipy.optimize import linear_sum_assignment

DEFAULT_CHANNELS = tuple(range(6))


def parse_channels(value):
    channels = tuple(int(part.strip()) for part in value.split(","))
    if len(channels) < 3 or len(set(channels)) != len(channels) or not set(channels) <= set(DEFAULT_CHANNELS):
        raise ValueError("请选择至少三路互不重复的 CH0–CH5，例如 0,1,2,3,4,5")
    return channels


def geometry():
    """Provisional channel order. Measure physical mapping before using for acceptance."""
    theta = np.deg2rad([90, 30, 330, 270, 210, 150])
    return .04 * np.stack([np.sin(theta), np.cos(theta)], axis=1)


def correlate(a, b, max_lag):
    a, b = np.asarray(a), np.asarray(b)
    if a.ndim != 1 or a.shape != b.shape or not 0 <= max_lag < len(a):
        raise ValueError("Equal 1-D inputs and a valid lag bound required")
    lags = np.arange(-max_lag, max_lag + 1)
    size = 2 * len(a)
    cross = np.fft.rfft(a - a.mean(), size) * np.fft.rfft(b - b.mean(), size).conj()
    coefficients = np.fft.irfft(cross / np.maximum(abs(cross), 1e-12), size)[lags]
    peak = coefficients.argmax()
    return int(lags[peak]), float(coefficients[peak])


@dataclass(frozen=True)
class Direction:
    angle: float | None
    confidence: float
    pairs: int
    timestamp: float
    speech: float = 0
    levels: tuple = ()
    uv: tuple | None = None


class Localizer:
    def __init__(self, positions=None, channels=DEFAULT_CHANNELS, gate=None, native=None):
        self.positions = np.asarray(geometry() if positions is None else positions, dtype=float)
        self.channels = tuple(channels)
        if self.positions.shape != (6, 2) or not np.isfinite(self.positions).all():
            raise ValueError("Six finite microphone (x, y) coordinates required")
        if len(set(channels)) != len(channels) or not set(channels) <= set(range(6)):
            raise ValueError("Select distinct raw channels from CH0–CH5")
        self.gate, self.native = gate, native
        self.angles = np.arange(-180, 180, 2)
        r = np.deg2rad(self.angles)
        self.units = np.stack((np.sin(r), np.cos(r)), axis=1)
        self.build_delays()

    def build_delays(self, speed=343):
        self.window = np.hanning(2048)
        f = np.fft.rfftfreq(4096, 1 / 48000)
        self.band = (f >= 200) & (f <= 7500)
        self.pairs = []
        for i, j in combinations(self.channels, 2):
            delta = self.positions[j] - self.positions[i]
            bound = int(np.ceil(np.linalg.norm(delta) * 48000 / speed))
            self.pairs.append((i, j, np.arange(-bound, bound + 1),
                               (self.units @ delta) * 48000 / speed))

    def analyze(self, block, timestamp=None):
        t = time.monotonic() if timestamp is None else timestamp
        x = np.asarray(block)
        if x.shape != (2048, 8) or not np.isfinite(x).all():
            return Direction(None, 0, 0, t)
        x = x.astype(float) / (32768 if np.issubdtype(x.dtype, np.integer) else 1)
        x -= x.mean(axis=0, keepdims=True)
        levels = np.sqrt(np.mean(x*x, axis=0))
        active = [ch for ch in self.channels if levels[ch] > .0004]
        if len(active) < 3:
            return Direction(None, 0, 0, t, levels=tuple(levels))
        power = float(np.median(levels[active]))
        speech = float(np.median([self.gate.predict(x[:, ch]) for ch in active])) if self.gate else 1.
        if power < .001 or (self.gate and speech < self.gate.threshold):
            return Direction(None, 0, 0, t, speech, tuple(levels))
        pairs = [pair for pair in self.pairs if pair[0] in active and pair[1] in active]
        count = len(pairs)
        if not count:
            return Direction(None, 0, 0, t, speech, tuple(levels))
        scores = self.native.score(x, pairs, len(self.angles)) if self.native else self.score(x, pairs)
        peak = int(scores.argmax())
        angle = self.angles[peak]
        delta = np.abs((self.angles - angle + 180) % 360 - 180)
        margin = scores[peak] - scores[delta > 24].max()
        confidence = float(np.clip(scores[peak] * 2.8 + 4 * margin, 0, 1))
        # Competing separated peaks have weak directional evidence even at high power.
        if scores[peak] < .018 or margin < .18 * scores[peak]:
            angle = None
        return Direction(None if angle is None else float(angle), confidence, count, t, speech, tuple(levels))

    def score(self, samples, pairs):
        spec = np.fft.rfft(samples * self.window[:, None], 4096, axis=0)
        scores = np.zeros(len(self.angles))
        for i, j, lags, expected in pairs:
            cross = spec[:, i] * spec[:, j].conj()
            corr = np.fft.irfft(np.where(self.band, cross / np.maximum(abs(cross), 1e-12), 0), 4096)
            scores += np.interp(expected, lags, corr[lags])
        return scores / len(pairs)


@dataclass(frozen=True)
class Calibration:
    angles: tuple = ()
    image_x: tuple = ()
    fov: float = 70
    yaw: float = 0

    @property
    def measured(self):
        return bool(self.angles)

    @classmethod
    def fit(cls, samples):
        samples = list(samples)
        arr = np.asarray(samples, dtype=float)
        if arr.ndim != 2 or arr.shape[1] != 2 or len(arr) < 4 or not np.isfinite(arr).all():
            raise ValueError("Provide four or more finite (DOA, image x) points")
        a, x = arr[np.argsort(arr[:, 0])].T
        dx = np.diff(x)
        if (abs(a) >= 90).any() or (np.diff(a) <= 0).any() or not ((dx > 0).all() or (dx < 0).all()):
            raise ValueError("Calibration requires distinct forward angles and monotonic image x")
        if x.min() < 0 or x.max() > 1:
            raise ValueError("Image x must be normalized to [0, 1]")
        return cls(tuple(a), tuple(x))

    def x(self, angle):
        if self.measured:
            if not self.angles[0] <= angle <= self.angles[-1]:
                return None
            return float(np.interp(angle, self.angles, self.image_x))
        a = (angle - self.yaw + 180) % 360 - 180
        if abs(a) > self.fov / 2:
            return None
        return .5 + .5 * math.tan(math.radians(a)) / math.tan(math.radians(self.fov/2))


@dataclass(frozen=True)
class Track:
    id: int
    box: tuple
    timestamp: float
    motion: float = 0.

    @property
    def center(self):
        return self.box[0] + self.box[2] / 2


def overlap(a, b):
    x = max(0, min(a[0]+a[2], b[0]+b[2]) - max(a[0], b[0]))
    y = max(0, min(a[1]+a[3], b[1]+b[3]) - max(a[1], b[1]))
    return x*y / max(1e-9, a[2]*a[3]+b[2]*b[3]-x*y)


class Tracker:
    def __init__(self):
        self.next_id = 1
        self.tracks = {}

    def update(self, boxes, now):
        self.tracks = {i:t for i,t in self.tracks.items() if now - t.timestamp <= .5}
        prior = list(self.tracks.values())
        boxes = list(boxes)
        matched = set()
        if prior and boxes:
            def cost(a, b):
                distance = math.hypot(a[0]+a[2]/2-b[0]-b[2]/2, a[1]+a[3]/2-b[1]-b[3]/2)
                return 10 if distance > .18 else distance + .12*(1-overlap(a,b))
            matrix = np.array([[cost(t.box, b) for b in boxes] for t in prior])
            rows, cols = linear_sum_assignment(matrix)
            for i, j in zip(rows, cols):
                if matrix[i,j] < 10:
                    t = prior[i]
                    smooth = tuple(.25*a+.75*b for a,b in zip(t.box, boxes[j]))
                    self.tracks[t.id] = Track(t.id, smooth, now)
                    matched.add(j)
        for j, box in enumerate(boxes):
            if j not in matched:
                self.tracks[self.next_id] = Track(self.next_id, tuple(box), now)
                self.next_id += 1
        return sorted(self.tracks.values(), key=lambda t:t.id)


def match_face(direction, tracks, now, calibration):
    if direction.angle is None or direction.confidence < .23 or abs(now-direction.timestamp) > .25:
        return None
    x = calibration.x(direction.angle)
    if x is None:
        return None
    nearest = sorted((abs(t.center-x), t.id) for t in tracks if abs(now-t.timestamp) <= .25)
    if not nearest or nearest[0][0] > .17:
        return None
    if len(nearest) > 1 and nearest[1][0]-nearest[0][0] < .07:
        return None
    return nearest[0][1]


class Speaker:
    def __init__(self, settle=.35):
        self.settle = settle
        self.lock = self.candidate = None
        self.since = self.locked_at = self.seen = -math.inf

    def update(self, candidate, tracks, now):
        if self.lock is not None and self.lock not in {t.id for t in tracks}:
            self.lock = None
        if candidate != self.candidate:
            self.candidate, self.since = candidate, now
        if candidate is not None and candidate == self.lock:
            self.seen = now
        elif candidate is not None and now-self.since >= self.settle and (
                self.lock is None or now-self.locked_at >= .65):
            self.lock, self.seen, self.locked_at = candidate, now, now
        elif now-self.seen > 1.05:
            self.lock = None
        return self.lock


def crop(box, size):
    width, height = size
    if box is None:
        return 0, 0, width, height
    x, y, w, h = box
    scale = min(1., max(.38, 3.4*h, 2.6*w))
    cw, ch = round(width*scale), round(height*scale)
    cx, cy = (x+w/2)*width, (y+.85*h)*height
    return int(np.clip(round(cx-cw/2), 0, width-cw)), int(np.clip(round(cy-ch/2), 0, height-ch)), cw, ch
