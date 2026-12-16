"""Train and run a small speech presence gate on 48 kHz audio."""

from dataclasses import dataclass
import json
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit


def features(samples):
    signal = np.asarray(samples, dtype=float)
    rms = float(np.sqrt(np.mean(signal ** 2)))
    signal = signal - signal.mean()
    spectrum = np.abs(np.fft.rfft(signal * np.hanning(len(signal)))) ** 2
    frequencies = np.fft.rfftfreq(len(signal), 1 / 48000)
    total = spectrum.sum() + 1e-16
    shares = spectrum / total
    # A narrow tone and broadband noise can have the same RMS as voiced audio.
    entropy = -np.sum(shares * np.log(shares + 1e-16)) / np.log(len(shares))
    return np.array([
        np.log10(rms + 1e-8),
        spectrum[(frequencies >= 100) & (frequencies < 1200)].sum() / total,
        spectrum[(frequencies >= 1200) & (frequencies < 3700)].sum() / total,
        spectrum[(frequencies >= 3700) & (frequencies < 8000)].sum() / total,
        entropy,
        np.max(shares),
    ])


def room_features(samples):
    """Describe the common 100–7500 Hz band in speech and environmental recordings."""
    signal = np.asarray(samples, dtype=float)
    signal = signal - signal.mean()
    bins = np.fft.rfftfreq(4096, 1 / 48000)
    power = np.abs(np.fft.rfft(signal * np.hanning(len(signal)), 4096)) ** 2
    band = (bins >= 100) & (bins <= 7500)
    power[~band] = 0.
    selected = power[band]
    total = selected.sum()
    shares = selected / max(total, 1e-16)
    edges = (100, 300, 650, 1250, 2300, 3700, 5300, 7501)
    band_levels = [np.log10(np.sum(power[(bins >= low) & (bins < high)]) / max(total, 1e-16) + 1e-5)
                   for low, high in zip(edges, edges[1:])]
    cdf = np.cumsum(shares)
    rolloffs = [bins[band][min(np.searchsorted(cdf, value), len(cdf)-1)] / 7500
                for value in (.25, .50, .85)] if total > 1e-16 else [0., 0., 0.]
    correlation = np.fft.irfft(power, 4096)
    periodicity = max(0., np.max(correlation[120:601])) / max(correlation[0], 1e-16)
    entropy = -np.sum(shares * np.log(shares + 1e-16)) / np.log(len(shares))
    rms = np.sqrt(np.mean(signal**2))
    return np.array([np.log10(rms + 1e-8), *band_levels, *rolloffs, entropy, np.max(shares), periodicity])


EXTRACTORS = {"basic": features, "room": room_features}


@dataclass(frozen=True)
class Gate:
    mean: np.ndarray
    scale: np.ndarray
    weights: np.ndarray
    bias: float
    feature_set: str = "basic"
    threshold: float = .35

    def predict(self, samples):
        return float(self.probabilities(EXTRACTORS[self.feature_set](samples)))

    def probabilities(self, data):
        return expit((data - self.mean) / self.scale @ self.weights + self.bias)

    @classmethod
    def load(cls, path):
        values = json.loads(Path(path).read_text(encoding="utf-8"))
        feature_set = values.get("feature_set", "basic")
        threshold = float(values.get("threshold", .35))
        if feature_set not in EXTRACTORS or not 0 < threshold < 1:
            raise ValueError("Invalid speech gate feature set or threshold")
        vectors = [np.asarray(values[name], dtype=float) for name in ("mean", "scale", "weights")]
        dimension = EXTRACTORS[feature_set](np.zeros(2048)).size
        if any(vector.shape != (dimension,) or not np.isfinite(vector).all() for vector in vectors):
            raise ValueError("Invalid speech gate parameters")
        if np.any(vectors[1] <= 0) or not np.isfinite(values["bias"]):
            raise ValueError("Invalid speech gate scale or bias")
        return cls(*vectors, values["bias"], feature_set, threshold)


def examples(count, seed):
    rng = np.random.default_rng(seed)
    times = np.arange(2048) / 48000
    frequency = np.fft.rfftfreq(len(times), 1 / 48000)
    for i in range(count):
        voice = i % 2
        white = rng.standard_normal(len(times))
        pink = np.fft.irfft(np.fft.rfft(white) / np.sqrt(1 + frequency / 60))
        pink /= pink.std()
        if voice:
            f0 = rng.uniform(85, 290)
            phonation = np.zeros_like(times)
            formants = rng.uniform([350, 1000, 2300], [900, 2100, 3400])
            for harmonic in range(1, 25):
                hz = harmonic * f0
                gain = .15 / harmonic + np.sum(np.exp(-.5 * ((hz - formants) / 200) ** 2))
                phonation += gain * np.sin(2 * np.pi * hz * times + rng.uniform(0, 2 * np.pi))
            phonation /= phonation.std()
            envelope = .5 + .5 * np.sin(2 * np.pi * rng.uniform(2, 12) * times + rng.uniform(0, 4))
            samples = phonation * envelope + rng.uniform(.03, .28) * pink
        else:
            hum = np.sin(2 * np.pi * rng.uniform(45, 420) * times)
            fan = hum + .4 * np.sin(2 * np.pi * rng.uniform(550, 1350) * times) + .2 * pink
            transient = pink * np.exp(-np.abs(times - rng.uniform(0, .04)) / .003)
            samples = (white, pink, hum, fan, transient, np.zeros_like(times))[(i // 2) % 6]
        yield features(samples * 10 ** rng.uniform(-3.0, -0.6)), voice


def dataset(count, seed):
    data, labels = zip(*examples(count, seed))
    return np.array(data), np.array(labels)


def train(count=2400, seed=401):
    data, labels = dataset(count, seed)
    return fit(data, labels)


def fit(data, labels, feature_set="basic"):
    count = len(data)
    mean, scale = data.mean(axis=0), np.maximum(data.std(axis=0), 1e-6)
    design = np.column_stack(((data - mean) / scale, np.ones(count)))

    def objective(weights):
        logits = design @ weights
        loss = np.mean(np.logaddexp(0, logits) - labels * logits)
        gradient = design.T @ (expit(logits) - labels) / count
        return loss + .001 * (weights @ weights), gradient + .002 * weights

    fitted = minimize(objective, np.zeros(design.shape[1]), jac=True, method="L-BFGS-B")
    if not fitted.success:
        raise RuntimeError(fitted.message)
    return Gate(mean, scale, fitted.x[:-1], float(fitted.x[-1]), feature_set)


def evaluate(gate, count=800, seed=402):
    data, labels = dataset(count, seed)
    return {**evaluate_data(gate, data, labels), "seed": seed}


def evaluate_data(gate, data, labels, threshold=.5):
    prediction = gate.probabilities(data) >= threshold
    tp = int(np.sum(prediction & (labels == 1)))
    tn = int(np.sum(~prediction & (labels == 0)))
    fp = int(np.sum(prediction & (labels == 0)))
    fn = int(np.sum(~prediction & (labels == 1)))
    return {"count": len(labels), "tp": tp, "tn": tn, "fp": fp, "fn": fn,
            "balanced_accuracy": (tp / (tp + fn) + tn / (tn + fp)) / 2}


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("models/speech_gate.json"))
    args = parser.parse_args()
    gate = train()
    model = {"format": 1, "sample_rate": 48000, "window": 2048,
             "training": {"generator": "synthetic", "count": 2400, "seed": 401},
             "held_out": evaluate(gate), "mean": gate.mean.tolist(), "scale": gate.scale.tolist(),
             "weights": gate.weights.tolist(), "bias": gate.bias}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(model["held_out"]))


if __name__ == "__main__":
    main()
