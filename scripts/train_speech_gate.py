"""Train a speech presence gate with a speaker-disjoint LibriSpeech subset."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlencode
from urllib.request import urlopen

import numpy as np
from scipy.signal import resample_poly

from conference.vad import dataset, evaluate_data, features, fit, train as train_synthetic


DATASET = "openslr/librispeech_asr"
OFFSETS = tuple(range(0, 2400, 160))


def fetch(job):
    split, offset, cache = job
    query = urlencode({"dataset": DATASET, "config": "clean", "split": split, "offset": offset, "length": 1})
    descriptor = cache / f"{split}_{offset}.json"
    if descriptor.exists():
        meta = json.loads(descriptor.read_text(encoding="utf-8"))
        audio = cache / f'{meta["id"]}.flac'
        if audio.exists():
            return meta, audio
    with urlopen(f"https://datasets-server.huggingface.co/rows?{query}", timeout=20) as response:
        row = json.load(response)["rows"][0]["row"]
    utterance = row["id"]
    if not utterance.replace("-", "").isdigit():
        raise ValueError("Unexpected LibriSpeech utterance identifier")
    with urlopen(row["audio"][0]["src"], timeout=40) as response:
        data = response.read(4_000_000)
    if not data.startswith(b"fLaC"):
        raise ValueError(f"Could not fetch FLAC for {utterance}")
    audio = cache / f"{utterance}.flac"
    audio.write_bytes(data)
    meta = {"split": split, "offset": offset, "speaker": row["speaker_id"], "id": utterance}
    descriptor.write_text(json.dumps(meta), encoding="utf-8")
    return meta, audio


def cached_items(split, cache):
    items = []
    for descriptor in sorted(cache.glob(f"{split}_*.json")):
        meta = json.loads(descriptor.read_text(encoding="utf-8"))
        audio = cache / f'{meta["id"]}.flac'
        if audio.is_file():
            items.append((meta, audio))
    return sorted(items, key=lambda item: item[0]["offset"])


def fetch_with_retry(job):
    for attempt in range(3):
        try:
            return fetch(job)
        except (OSError, ValueError, IndexError, KeyError) as error:
            if attempt == 2:
                print(f"{job[0]} offset={job[1]} unavailable: {error}", file=sys.stderr)
                return None
            time.sleep(.5 * (attempt+1))


def real_features(items, seed):
    import soundfile as sf

    rng = np.random.default_rng(seed)
    collected = []
    for _, path in items:
        pcm, rate = sf.read(BytesIO(path.read_bytes()))
        if rate != 16000 or pcm.ndim != 1:
            raise ValueError(f"Unexpected LibriSpeech format: {path}")
        pcm = resample_poly(pcm, 3, 1)
        for i in range(0, len(pcm) - 2047, 2304):
            segment = pcm[i:i+2048]
            rms = float(np.sqrt(np.mean(segment**2)))
            if rms < .018:
                continue
            noise = rng.standard_normal(len(segment))
            noise = np.fft.irfft(np.fft.rfft(noise) / np.sqrt(1 + np.fft.rfftfreq(len(noise)) * 300))
            snr = rng.uniform(8, 32)
            mixture = segment/rms + noise / noise.std() * 10**(-snr/20)
            collected.append(features(mixture * 10**rng.uniform(-2.6, -1)))
    return np.array(collected)


def mixed_set(items, seed, minimum):
    real = real_features(items, seed)
    if len(real) < minimum:
        raise RuntimeError(f"Expected at least {minimum} speech windows, got {len(real)}")
    generated, labels = dataset(len(real)*2, seed)
    negatives = generated[labels == 0]
    return np.concatenate((real, negatives)), np.repeat([1, 0], len(real))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("artifacts/datasets/librispeech_subset"))
    parser.add_argument("--output", type=Path, default=Path("models/speech_gate.json"))
    parser.add_argument("--cached-only", action="store_true")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    parts = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for split in ("validation", "test"):
            jobs = ((split, offset, args.cache) for offset in OFFSETS)
            parts[split] = (cached_items(split, args.cache) if args.cached_only else
                            [item for item in pool.map(fetch_with_retry, jobs) if item])
    train, test = parts["validation"], parts["test"]
    train_ids = {item[0]["speaker"] for item in train}
    test_ids = {item[0]["speaker"] for item in test}
    if len(train_ids) < 8 or len(test_ids) < 8 or train_ids & test_ids:
        raise RuntimeError("Training and test speakers must be disjoint and each set needs eight")
    x, y = mixed_set(train, 411, 400)
    x_test, y_test = mixed_set(test, 412, 400)
    generated, labels = dataset(1200, 413)
    gate = fit(np.concatenate((x, generated)), np.concatenate((y, labels)))
    score = evaluate_data(gate, x_test, y_test)
    baseline = evaluate_data(train_synthetic(), x_test, y_test)
    score["positive_source"] = "LibriSpeech test-clean, energy-selected speech with synthetic noise"
    score["negative_source"] = "synthetic environmental sounds and silence"
    result = {"format": 1, "sample_rate": 48000, "window": 2048,
              "training": {"real_speech_windows": int(sum(y)), "matched_synthetic_negatives": int(len(y)-sum(y)),
                           "additional_synthetic_windows": 1200,
                           "seeds": [411, 413], "dataset": "LibriSpeech/OpenSLR 12", "speakers": sorted(train_ids)},
              "held_out": {**score, "seed": 412, "speakers": sorted(test_ids)},
              "synthetic_only_baseline_on_same_test": baseline,
              "sources": {split: [meta for meta, _ in items] for split, items in parts.items()},
              "mean": gate.mean.tolist(), "scale": gate.scale.tolist(), "weights": gate.weights.tolist(),
              "bias": gate.bias}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"training": result["training"], "held_out": result["held_out"], "baseline": baseline}))


if __name__ == "__main__":
    main()
