"""Train a local speech gate with disjoint speakers and recorded noise sources."""

import argparse
from dataclasses import replace
from math import gcd
import json
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly
import soundfile as sf

from conference.vad import EXTRACTORS, Gate, evaluate_data, fit
from prepare_room_noise import CACHE, REVISION, selection
from train_speech_gate import cached_items

WINDOW = 2048


def read_audio(path):
    samples, rate = sf.read(path, dtype="float64", always_2d=True)
    mono = samples.mean(axis=1)
    # Band-limited preprocessing for both corpora so their native sample rates
    # cannot become a shortcut for distinguishing speech from background.
    divisor = gcd(16000, rate)
    return resample_poly(resample_poly(mono, 16000//divisor, rate//divisor), 3, 1)


def windows(signal, hop, minimum):
    for start in range(0, len(signal)-WINDOW+1, hop):
        block = signal[start:start+WINDOW]
        block = block - block.mean()
        rms = np.sqrt(np.mean(block**2))
        if rms >= minimum:
            yield block/rms


def build_split(speech, noise, cache, seed):
    rng = np.random.default_rng(seed)
    background = [(block, row["category"]) for row in noise
                  for block in windows(read_audio(cache / row["filename"]), 3072, .0003)]
    voices = [block for _, path in speech for block in windows(read_audio(path), WINDOW, .016)]
    if min(len(background), len(voices)) < 200:
        raise RuntimeError(f"Insufficient samples for train/evaluation: {len(voices)} speech, {len(background)} noise")

    samples, labels, groups = [], [], []

    def add(block, label, group):
        samples.append(block * 10**rng.uniform(-2.75, -1.05))
        labels.append(label)
        groups.append(group)

    for i, voice in enumerate(voices):
        noise_block, _ = background[int(rng.integers(len(background)))]
        snr = (0, 5, 10, 20, None)[i % 5]
        if snr is not None:
            mixture = voice + noise_block * 10**(-snr/20)
            add(mixture / np.sqrt(np.mean(mixture**2)), 1, f"speech_{snr}db")
        else:
            add(voice, 1, "speech_clean")
    for noise_block, category in background:
        add(noise_block, 0, category)
    for i in range(max(16, len(background)//12)):
        samples.append(np.zeros(WINDOW) if i % 2 else rng.normal(0., .0001, WINDOW))
        labels.append(0)
        groups.append("silence_or_quiet")
    extracted = {name: np.array([extract(block) for block in samples]) for name, extract in EXTRACTORS.items()}
    return extracted, np.array(labels), np.array(groups)


def scores(gate, data, labels):
    return evaluate_data(gate, data[gate.feature_set], labels, gate.threshold)


def select_by_validation(training, validation):
    train_data, train_y, _ = training
    val_data, val_y, _ = validation
    candidates = []
    for feature_set, train_x in train_data.items():
        gate = fit(train_x, train_y, feature_set)
        probabilities = gate.probabilities(val_data[feature_set])
        for step in range(6, 35):
            threshold = step / 40
            predicted = probabilities >= threshold
            ba = (predicted[val_y == 1].mean() + (~predicted[val_y == 0]).mean()) / 2
            candidates.append((ba, -abs(threshold-.5), replace(gate, threshold=threshold)))
    return max(candidates, key=lambda item: item[:2])[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speech-cache", type=Path, default=Path("artifacts/datasets/librispeech_subset"))
    parser.add_argument("--noise-cache", type=Path, default=CACHE)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("models/speech_gate.json"))
    args = parser.parse_args()

    dev = cached_items("validation", args.speech_cache)
    test = cached_items("test", args.speech_cache)
    speakers = sorted({meta["speaker"] for meta, _ in dev})
    val_speakers = set(speakers[::3])
    split_speech = {"train": [item for item in dev if item[0]["speaker"] not in val_speakers],
                    "validation": [item for item in dev if item[0]["speaker"] in val_speakers], "test": test}
    split_ids = {name: {meta["speaker"] for meta, _ in items} for name, items in split_speech.items()}
    if (not all(len(items) >= 3 for items in split_ids.values())
            or len(set.union(*split_ids.values())) != sum(map(len, split_ids.values()))):
        raise RuntimeError("Need at least three distinct speakers per disjoint split")
    noise = selection(args.noise_cache)
    split_folds = {"train": (1, 2, 3), "validation": (4,), "test": (5,)}
    split_noise = {name: [row for row in noise if int(row["fold"]) in folds] for name, folds in split_folds.items()}
    split_sources = [{row["src_file"] for row in rows} for rows in split_noise.values()]
    if len(set.union(*split_sources)) != sum(map(len, split_sources)):
        raise RuntimeError("Background recording source appears in more than one split")
    seeds = {"train": 4011, "validation": 4012, "test": 4013}
    train, validation, held_out = [build_split(split_speech[name], split_noise[name], args.noise_cache, seeds[name])
                                   for name in ("train", "validation", "test")]
    gate = select_by_validation(train, validation)
    baseline = Gate.load(args.baseline)
    test_data, test_labels, test_groups = held_out
    predictions = gate.probabilities(test_data[gate.feature_set]) >= gate.threshold
    group_metrics = {group: {"count": int(np.sum(test_groups == group)),
                             "correct_rate": float(np.mean(predictions[test_groups == group] ==
                                                           test_labels[test_groups == group]))}
                     for group in sorted(set(test_groups))}
    result = {
        "format": 2, "sample_rate": 48000, "window": WINDOW, "feature_set": gate.feature_set,
        "threshold": gate.threshold, "mean": gate.mean.tolist(), "scale": gate.scale.tolist(),
        "weights": gate.weights.tolist(), "bias": gate.bias,
        "training": {"speech": "LibriSpeech/OpenSLR 12", "noise": "ESC-50", "noise_revision": REVISION,
                     "seeds": seeds, "speech_ids": {name: sorted(ids) for name, ids in split_ids.items()},
                     "speech_files": {name: [meta["id"] for meta, _ in items] for name, items in split_speech.items()},
                     "noise_files": {name: [row["filename"] for row in rows] for name, rows in split_noise.items()},
                     "window_counts": {name: {"speech": int(np.sum(batch[1])), "background": int(np.sum(batch[1] == 0))}
                                       for name, batch in zip(seeds, (train, validation, held_out))}},
        "validation": scores(gate, validation[0], validation[1]),
        "held_out": scores(gate, test_data, test_labels),
        "baseline_on_same_test": scores(baseline, test_data, test_labels),
        "held_out_by_condition": group_metrics,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    Gate.load(temporary)
    temporary.replace(args.output)
    print(json.dumps({key: result[key] for key in ("feature_set", "threshold", "validation", "held_out",
                                                   "baseline_on_same_test")}, indent=2))


if __name__ == "__main__":
    main()
