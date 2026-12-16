"""Compare every SRP score across separate Windows/WSL Python environments."""

import argparse
import ctypes as ct
import gzip
import json
import math
from pathlib import Path


def prepare(path):
    from conference.core import Localizer
    from test_conference import wavefront

    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        for channel_count in (5, 6):
            locator = Localizer(channels=(0, 1, 3, 4, 5) if channel_count == 5 else tuple(range(6)))
            pairs = locator.pairs
            geometry = {"indices": [v for a, b, _, _ in pairs for v in (a, b)],
                        "bounds": [int(lags[-1]) for _, _, lags, _ in pairs],
                        "expected": [float(value) for _, _, _, values in pairs for value in values]}
            for angle in range(-180, 180, 30):
                for snr in (0, 15):
                    signal = wavefront(angle, snr, seed=angle+181, dead=channel_count == 5)
                    signal -= signal.mean(axis=0)
                    case = {"samples": signal.ravel().tolist(), "scores": locator.score(signal, pairs).tolist(),
                            "angle": angle, "snr": snr, "channels": channel_count, **geometry}
                    stream.write(json.dumps(case, separators=(",", ":"))+"\n")


def check(path, library):
    srp = ct.CDLL(str(Path(library).resolve())).ee401_srp
    dp, ip = ct.POINTER(ct.c_double), ct.POINTER(ct.c_int)
    srp.argtypes = (dp, ip, ip, dp, ct.c_int, ct.c_int, dp)
    srp.restype = ct.c_int

    def vector(case, name, dtype):
        values = case[name]
        return (dtype * len(values))(*values)

    compared = cases = 0
    largest = 0.
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            case = json.loads(line)
            angles = len(case["scores"])
            answer = (ct.c_double * angles)()
            rc = srp(vector(case, "samples", ct.c_double), vector(case, "indices", ct.c_int),
                     vector(case, "bounds", ct.c_int), vector(case, "expected", ct.c_double),
                     len(case["bounds"]), angles, answer)
            if rc:
                raise RuntimeError(f"Native solver returned {rc}")
            for actual, expected in zip(answer, case["scores"], strict=True):
                largest = max(largest, abs(actual-expected))
                if not math.isclose(actual, expected, rel_tol=0, abs_tol=1e-10):
                    raise AssertionError((case["angle"], case["snr"], case["channels"], actual, expected))
            cases += 1
            compared += angles
    if cases != 48:
        raise AssertionError(f"Expected 48 cases, compared {cases}")
    print(json.dumps({"cases": cases, "scores_compared": compared, "max_abs_diff": largest}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare").add_argument("vectors", type=Path)
    runner = sub.add_parser("check")
    runner.add_argument("vectors", type=Path)
    runner.add_argument("--library", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.vectors)
    else:
        check(args.vectors, args.library)
