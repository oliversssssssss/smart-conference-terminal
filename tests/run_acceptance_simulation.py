"""Deterministic full-circle DOA and three-speaker integration simulation."""

import argparse
import json
from pathlib import Path

import numpy as np

from conference.core import Calibration, Localizer, Tracker
from conference.field import circular_error, speaker_trials
from conference.runtime import Audio, Presentation, Video
from test_conference import wavefront


def run():
    angular = []
    for dead in (True, False):
        localizer = Localizer(channels=(0, 1, 3, 4, 5) if dead else tuple(range(6)))
        for snr in (0, 10, 20):
            errors = []
            for angle in range(-180, 180, 15):
                for repeat in range(5):
                    signal = wavefront(angle, snr, seed=(angle+181)*9+repeat, dead=dead)
                    observed = localizer.analyze(signal).angle
                    if observed is not None:
                        errors.append(abs(circular_error(observed, angle)))
            angular.append({"channels": 5 if dead else 6, "snr_db": snr, "trials": 120,
                            "estimated": len(errors), "median_deg": float(np.median(errors)),
                            "p95_deg": float(np.percentile(errors, 95)), "max_deg": float(np.max(errors))})

    tracker, localizer = Tracker(), Localizer()
    # Exact simulated room projection. A real room needs independently measured points.
    calibration = Calibration.fit([(-35, .07), (-20, .24), (0, .5), (20, .76), (35, .93)])
    present = Presentation(calibration)
    present.mode = "auto"
    frame = np.zeros((360, 640, 3), np.uint8)
    boxes = [(.18, .25, .12, .20), (.44, .25, .12, .20), (.70, .25, .12, .20)]
    records = []
    for trial in range(30):
        expected = trial % 3 + 1
        records.append({"event": "truth", "time": 2.*trial, "id": expected})
        for step in range(40):
            timestamp = trial*2 + step*.05
            tracks = tuple(tracker.update(boxes, timestamp))
            angle = (expected-2)*20 if step not in (12, 13) else -(expected-2)*20
            pcm = wavefront(angle, 10, seed=trial*100+step)
            direction = localizer.analyze(pcm, timestamp=timestamp-.035)
            present.update(Video(frame, tracks, timestamp, 20), Audio(direction, pcm))
            records.append({"event": "frame", "time": timestamp, "mode": "auto", "target": present.target})
    speaker = speaker_trials(records)
    result = {"evidence_type": "synthetic", "doa": angular, "speaker": speaker}
    assert all(row["estimated"] == row["trials"] and row["p95_deg"] <= 9 for row in angular)
    assert speaker["lock_rate"] == 1 and speaker["first_lock_p95_s"] <= 1.5
    assert speaker["wrong_switches"] == 0
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(run(), indent=2) + "\n", encoding="utf-8")
