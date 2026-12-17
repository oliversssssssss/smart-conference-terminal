"""Fit a geometry-dependent reliable-speech classifier from local, source-disjoint corpora."""
import argparse
import json
from pathlib import Path
from dataclasses import replace
import numpy as np

from conference.av04 import Array, Front, WEIGHTS, ROOT, bandpass, horizontal
from conference.native import NativeSRP
from conference.vad import fit, evaluate_data
from train_room_speech_gate import read_audio, windows, CACHE, selection, cached_items

F = np.fft.rfftfreq(2048)


def propagate(signal, positions, uv, distance, speed):
    # Spherical direct path including a range of heights and source distances.
    p = distance*np.r_[uv, np.sqrt(1-np.dot(uv, uv))]
    r = np.linalg.norm(np.c_[positions, np.zeros(6)]-p, axis=1)
    delay = (r-distance)*48000/speed
    return np.fft.irfft(np.fft.rfft(signal)[:, None]*np.exp(-2j*np.pi*F[:, None]*delay),
                        axis=0)*(distance/r)


def make_scene(rng, loc, voices, noises, kind):
    def source(pool, uv):
        s = pool[rng.integers(len(pool))]
        pos = loc.positions+rng.normal(0, .00035, (6, 2))
        y = propagate(s, pos, uv, rng.uniform(.6, 3.5), rng.uniform(339, 347))
        for _ in range(2):
            wall = rng.uniform(-.65, .65, 2)
            echo = propagate(np.roll(s, rng.integers(150, 900)), pos, wall, 5., 343)
            y += rng.uniform(.04, .42)*echo
        return y

    uv = rng.uniform([-.72, -.44], [.72, .44])
    noise = rng.normal(size=(2048, 6))
    bg = source(noises, rng.uniform(-.65, .65, 2))
    if kind == "noise":
        y = bg
    elif kind == "diffuse":
        y = noise
    else:
        y = source(voices, uv)
        if kind == "overlap":
            y += source(voices, [-.58 if uv[0] > 0 else .58, 0.])
        y += 10**(-rng.uniform(0, 24)/20)*bg
    y += rng.uniform(.01, .23)*noise
    y *= rng.uniform(.8, 1.2, 6)*10**rng.uniform(-3.25, -1.25)
    pcm = np.zeros((2048, 8))
    pcm[:, :6] = np.clip(y, -1, 1)
    return pcm, uv


def batch(loc, voices, noises, count, seed):
    rng = np.random.default_rng(seed)
    rows, labels, errors, types = [], [], [], []
    for i in range(count):
        kind = ("voice", "noise", "voice", "diffuse", "voice", "overlap", "voice", "noise")[i%8]
        pcm, truth = make_scene(rng, loc, voices, noises, kind)
        row, estimate = loc.extract(bandpass(pcm), loc.pairs, loc.channels)
        rows.append(row)
        errors.append(abs(horizontal(estimate)-horizontal(truth)))
        labels.append(int(kind == "voice" and np.linalg.norm(estimate-truth) <= .17))
        types.append(kind)
    return np.array(rows), np.array(labels), np.array(errors), np.array(types)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--native", type=Path)
    parser.add_argument("--output", type=Path, default=WEIGHTS)
    args = parser.parse_args()
    loc = Front(Array.load(), native=NativeSRP(args.native) if args.native else None, model=None)
    corpus = ROOT/"artifacts/datasets/librispeech_subset"
    speech = cached_items("validation", corpus)+cached_items("test", corpus)
    noise = selection(CACHE)
    split = json.loads((ROOT/"models/speech_gate.json").read_text())["training"]
    seen_ids, seen_noise = set(), set()
    batches = []
    for name, count, seed in zip(("train", "validation", "test"), (3600, 960, 1440), (8041, 8042, 8043)):
        speakers = set(split["speech_ids"][name])
        files = [row for row in noise if row["filename"] in split["noise_files"][name]]
        sources = {r["src_file"] for r in files}
        utterances = [(m,p) for m,p in speech if m["id"] in split["speech_files"][name]]
        if (not speakers or not sources or {m["speaker"] for m,p in utterances} != speakers
                or seen_ids & speakers or seen_noise & sources):
            raise ValueError("Missing or overlapping training sources")
        seen_ids.update(speakers)
        seen_noise.update(sources)
        voices = [w for _,p in utterances for w in windows(read_audio(p), 2048, .016)]
        noises = [w for r in files for w in windows(read_audio(CACHE/r["filename"]), 3072, .0003)]
        print(name, len(voices), len(noises), flush=True)
        batches.append(batch(loc, voices, noises, count, seed))
    train, val, test = batches
    classifier = fit(*train[:2], feature_set="av04")
    def score(t):
        return evaluate_data(classifier, *val[:2], threshold=t)["balanced_accuracy"]
    threshold = max([i/40 for i in range(14, 33)], key=score)
    classifier = replace(classifier, threshold=threshold)
    x, labels, errors, kinds = test
    accepted = (classifier.probabilities(x) >= threshold) & (x[:, 0] >= .025) & (x[:, 1] > .002)
    good = accepted & (kinds == "voice")
    stats = {"classifier_validation": evaluate_data(classifier, *val[:2], threshold=threshold),
             "classifier_test": evaluate_data(classifier, x, labels, threshold=threshold),
             "accepted_of_total": {k: [int(sum(accepted & (kinds==k))), int(sum(kinds==k))]
                                   for k in sorted(set(kinds))},
             "voice_kept_horizontal_deg_p50_p95": np.percentile(errors[good], [50, 95]).tolist()}
    model = dict(format="av04-focus-v2", threshold=threshold, mean=classifier.mean.tolist(),
                 weights=classifier.weights.tolist(), scale=classifier.scale.tolist(), bias=classifier.bias,
                 training={"geometry":"AV04 D80", "seeds":[8041,8042,8043], "counts":[3600,960,1440],
                           "sources":"LibriSpeech and ESC-50 per speech_gate.json splits, simulated propagation",
                           "target":"single voice and direction cosine vector error <= 0.17"}, **stats)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    temporary = args.output.with_suffix(".tmp")
    temporary.write_text(json.dumps(model, indent=2, allow_nan=False)+"\n", encoding="utf8")
    Front(Array.load(), model=temporary)
    temporary.replace(args.output)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
