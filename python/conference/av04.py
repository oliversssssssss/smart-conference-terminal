"""Upright AV04. Search the disk of observable direction cosines, not the horizon."""
from dataclasses import dataclass
import json
import math
from pathlib import Path

import numpy as np
from scipy.special import expit

from .core import DEFAULT_CHANNELS, Direction, Localizer
from .vad import Gate, room_features

ROOT = Path(__file__).resolve().parents[2]
LAYOUT = ROOT / "config/av04_geometry.json"
WEIGHTS = ROOT / "models/av04_focus.json"


@dataclass(frozen=True)
class Array:
    positions: tuple
    mapping: tuple | None
    speed: float

    @classmethod
    def load(cls, path=LAYOUT):
        cfg = json.loads(Path(path).read_text(encoding="utf8"))
        if cfg["model"] != "MIEC-AV04" or cfg["units"]["length"] != "mm":
            raise ValueError("Expected MIEC-AV04 mm coordinates")
        audio = cfg["audio"]
        pts = np.asarray(audio["mic_xyz_mm"], dtype=float)
        if (pts.shape != (6, 3) or not np.allclose(pts[:, 2], 0)
                or not np.allclose(pts.mean(axis=0), 0, atol=.01)
                or not np.allclose(np.linalg.norm(pts, axis=1), 40, atol=.1)
                or not np.allclose(np.linalg.norm(pts-np.roll(pts, 1, axis=0), axis=1), 40, atol=.1)
                or not np.allclose(pts+np.roll(pts, 3, axis=0), 0, atol=.1)):
            raise ValueError("Expected six D80 ring positions in mm")
        order = audio["channel_for_P0_to_P5"]
        if order == [None]*6:
            # Arbitrary circular basis until a fixture or a guided screen fit resolves orientation.
            mapping = None
        elif len(order) == 6 and all(type(c) is int for c in order) and sorted(order) == list(range(6)):
            mapping = tuple(order)
            pts = pts[np.argsort(order)]
        else:
            raise ValueError("Need a complete permutation of CH0–5 or six nulls")
        speed = audio["speed_of_sound_m_s"]
        speed = 343. if speed is None else float(speed)
        if not 320 <= speed <= 365 or audio["measured_sample_rate_hz"] not in (None, 48000):
            raise ValueError("Check sound speed and 48 kHz sample rate")
        return cls(tuple(map(tuple, (pts[:, :2]/1000).tolist())), mapping, speed)


def horizontal(uv, axis=(1., 0.)):
    z = math.sqrt(max(0., 1.-np.dot(uv, uv)))
    return math.degrees(math.atan2(float(np.dot(uv, axis)), z))


def bandpass(x):
    # A smooth low-frequency roll-off limits rumble and low-bin spectral leakage.
    freq = np.fft.rfftfreq(len(x), 1/48000)
    gain = np.minimum(1., (freq/180.)**3) * np.clip((8500.-freq)/1000., 0., 1.)
    return np.fft.irfft(np.fft.rfft(x, axis=0)*gain[:, None], axis=0)


def read_layout(path):
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf8"))
    return Array.load(path) if isinstance(data, dict) else data


def localizer(layout, channels=DEFAULT_CHANNELS, gate=None, native=None):
    return (Front if isinstance(layout, Array) else Localizer)(layout, channels, gate, native)


class Front(Localizer):
    def __init__(self, layout, channels=DEFAULT_CHANNELS, gate=None, native=None, model=WEIGHTS):
        if len(channels) < 4:
            raise ValueError("AV04 至少需要四个独立的外圈通道")
        super().__init__(layout.positions, channels, gate, native)
        self.layout = layout
        self.speech_model = gate or Gate.load(ROOT/"models/speech_gate.json")
        # 0.04 direction-cosine spacing. The omitted grazing rim is outside the camera view.
        self.units = np.array([(u, v) for v in range(-24, 25) for u in range(-24, 25)
                               if u*u+v*v <= 24*24], dtype=float)/25
        self.angles = np.arange(len(self.units))
        self.build_delays(layout.speed)
        self.model = None
        if model is not None:
            m = json.loads(Path(model).read_text(encoding="utf8"))
            self.model = np.array([m[k] for k in ("mean", "scale", "weights")], dtype=float)
            self.bias, self.threshold = float(m["bias"]), float(m["threshold"])
            if (m["format"] != "av04-focus-v2" or self.model.shape != (3, 25)
                    or not np.isfinite(self.model).all() or min(self.model[1]) <= 0
                    or not np.isfinite(self.bias) or not 0 < self.threshold < 1):
                raise ValueError("Invalid AV04 spatial classifier")

    def extract(self, x, pairs, active):
        scores = self.native.score(x, pairs, len(self.units)) if self.native else self.score(x, pairs)
        # A second, speech-weighted map reduces votes from weak, noise-dominated
        # bins. Keep the agreement of both maps as a separate quality feature.
        spec = np.fft.rfft(x * self.window[:, None], 4096, axis=0)
        envelope = np.mean(abs(spec[:, active]), axis=1)
        weight = np.minimum(envelope**.7, np.percentile(envelope[self.band], 95)**.7)
        weight[~self.band] = 0
        weight *= self.band.sum()/max(weight.sum(), 1e-12)
        weighted = np.zeros_like(scores)
        for i, j, lags, expected in pairs:
            cross = spec[:, i]*spec[:, j].conj()
            gcc = np.fft.irfft(weight*cross/np.maximum(abs(cross), 1e-12))
            weighted += np.interp(expected, lags, gcc[lags])/len(pairs)
        base = scores
        scores = .42*base+.58*weighted
        idx = int(scores.argmax())
        uv = self.units[idx]
        peak = scores[idx]
        dist2 = ((self.units-uv)**2).sum(axis=1)
        rival = scores[dist2 > .33**2].max()
        shape = [peak, peak-rival, scores.std(), np.mean(scores > .8*peak),
                 peak-scores[dist2 > .55**2].max(), float(uv @ uv)]
        # Select a real microphone near the median level. Summing time-shifted signals
        # would attenuate high-frequency speech on oblique arrivals.
        levels = np.std(x[:, active], axis=0)
        ch = active[np.argsort(levels)[len(active)//2]]
        consistency = [base[idx], weighted[idx], base.max()-base[idx], weighted.max()-weighted[idx],
                       np.linalg.norm(self.units[base.argmax()]-self.units[weighted.argmax()])]
        return np.r_[shape, room_features(x[:, ch]), consistency], tuple(uv.tolist())

    def analyze(self, block, timestamp=None):
        import time
        t = time.monotonic() if timestamp is None else timestamp
        raw = np.asarray(block)
        if raw.shape != (2048, 8) or not np.isfinite(raw).all():
            return Direction(None, 0, 0, t)
        x = bandpass(raw.astype(float)/(32768 if np.issubdtype(raw.dtype, np.integer) else 1.))
        levels = tuple(np.std(x, axis=0).tolist())
        active = [i for i in self.channels if levels[i] > .00022]
        if len(active) < 4 or np.median([levels[i] for i in active]) < .00045:
            return Direction(None, 0, 0, t, levels=levels)
        if len({raw[:, i].tobytes() for i in active}) < len(active):
            return Direction(None, 0, 0, t, levels=levels)
        pairs = [p for p in self.pairs if p[0] in active and p[1] in active]
        features, uv = self.extract(x, pairs, active)
        if self.model is None:
            raise RuntimeError('Training mode has no inference weights')
        mean, scale, weights = self.model
        prob = float(expit((features-mean)/scale @ weights + self.bias))
        speech = float(np.median([self.speech_model.predict(x[:, i]) for i in active]))
        usable = (prob >= self.threshold and features[0] >= .025 and features[1] > .002
                  and (not self.gate or speech >= self.gate.threshold))
        return Direction(horizontal(uv) if usable and self.layout.mapping else None, prob, len(pairs), t, speech,
                         levels, uv if usable else None)
