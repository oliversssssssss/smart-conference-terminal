"""Score labelled DOA WAV trials and GUI speaker trials."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from .core import DEFAULT_CHANNELS, parse_channels
from .av04 import Array, localizer, read_layout
from .diagnostics import write


def circular_error(estimate, truth):
    return (estimate-truth+180) % 360-180


def angle_trials(manifest, locator):
    with manifest.open(newline="", encoding="utf-8-sig") as stream:
        samples = list(csv.DictReader(stream))
    trials = []
    for row in samples:
        truth = float(row["angle_deg"])
        if not np.isfinite(truth) or not -180 <= truth <= 180:
            raise ValueError("angle_deg must be in [-180,180]")
        path = manifest.parent / row["wav"]
        rate, pcm = wavfile.read(path)
        if rate != 48000 or pcm.dtype != np.int16 or pcm.ndim != 2 or pcm.shape[1] != 8:
            raise ValueError(f"Expected PCM16 48 kHz 8ch: {path}")
        frames = [locator.analyze(pcm[i:i+2048]) for i in range(0, len(pcm)-2047, 2880)]
        usable = [d for d in frames if d.angle is not None and d.confidence >= .23]
        estimate = error = None
        if usable:
            angles = np.array([d.angle for d in usable])
            distances = abs(circular_error(angles[:, None], angles[None, :]))
            estimate = float(angles[np.argmin(distances.sum(axis=1))])
            error = abs(circular_error(estimate, truth))
        trials.append({"file": str(path), "true_angle_deg": truth, "estimated_angle_deg": estimate,
                       "absolute_error_deg": error, "usable_windows": len(usable), "windows": len(frames),
                       "median_confidence": float(np.median([d.confidence for d in usable])) if usable else None,
                       "distance_m": row.get("distance_m"), "notes": row.get("notes")})
    errors = [item["absolute_error_deg"] for item in trials if item["absolute_error_deg"] is not None]
    counts = {}
    for trial in trials:
        angle = str(trial["true_angle_deg"])
        counts[angle] = counts.get(angle, 0) + 1
    return {"trials": trials, "labelled_trials": len(trials), "trials_with_estimate": len(errors),
            "repeats_by_angle": counts, "coverage_met": sum(n >= 5 for n in counts.values()) >= 5,
            "median_error_deg": float(np.median(errors)) if errors else None,
            "p95_error_deg": float(np.percentile(errors, 95)) if errors else None}


def speaker_trials(events):
    trials, trial, prior_target = [], None, None
    for event in events:
        when = float(event["time"])
        if event["event"] == "truth":
            trial = {"expected": event["id"], "first_lock_s": None, "wrong_switches": 0, "frames": 0}
            trials.append(trial)
            started = when
        elif event["event"] == "frame":
            target = event.get("target") if event.get("mode") == "auto" else None
            if trial is not None and when >= started:
                trial["frames"] += 1
                if target == trial["expected"] and trial["first_lock_s"] is None:
                    trial["first_lock_s"] = max(0, when-started)
                if target is not None and target != trial["expected"] and target != prior_target:
                    trial["wrong_switches"] += 1
            prior_target = target
    locks = [trial["first_lock_s"] for trial in trials if trial["first_lock_s"] is not None]
    participants = len({trial["expected"] for trial in trials})
    return {"trials": trials, "labelled_trials": len(trials), "distinct_labelled_ids": participants,
            "coverage_met": len(trials) >= 30 and participants >= 3,
            "lock_rate": len(locks)/len(trials) if trials else None,
            "first_lock_p50_s": float(np.median(locks)) if locks else None,
            "first_lock_p95_s": float(np.percentile(locks, 95)) if locks else None,
            "wrong_switches": sum(trial["wrong_switches"] for trial in trials)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    doa = sub.add_parser("doa")
    doa.add_argument("manifest", type=Path)
    doa.add_argument("--geometry", type=Path)
    doa.add_argument("--channels", type=parse_channels, default=DEFAULT_CHANNELS)
    speaker = sub.add_parser("speaker")
    speaker.add_argument("events", type=Path)
    for command in (doa, speaker):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "doa":
        geometry = read_layout(args.geometry)
        if isinstance(geometry, Array) and not geometry.mapping:
            parser.error("AV04 physical DOA requires a verified channel_for_P0_to_P5")
        result = angle_trials(args.manifest, localizer(geometry, args.channels))
    else:
        with args.events.open(encoding="utf-8") as stream:
            result = speaker_trials(json.loads(line) for line in stream if line.strip())
    write(args.output, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
