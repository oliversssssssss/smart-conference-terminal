"""Summarize measured CPU, RSS, throughput and errors over a live run."""

import argparse
import csv
import json
from pathlib import Path
import statistics


def output(csv_path, json_path):
    with csv_path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    steady = [row for row in rows if float(row["seconds"]) >= 30]
    if len(steady) < 4:
        raise ValueError("The profile needs at least four samples after startup")

    def measurements(key, scale=1):
        values = [float(row[key])/scale for row in steady if row[key]]
        if not values:
            return None
        width = max(1, len(values)//4)
        return {"min": min(values), "median": statistics.median(values), "max": max(values),
                "first_quarter_median": statistics.median(values[:width]),
                "last_quarter_median": statistics.median(values[-width:])}

    with json_path.open(encoding="utf-8") as stream:
        summary = json.load(stream)
    result = {"reported_seconds": summary["elapsed_seconds"], "samples": len(rows),
              "fps": measurements("fps_window"), "cpu_percent": measurements("process_cpu_pct"),
              "rss_mib": measurements("process_rss_bytes", 1024**2),
              "cpu_temp_c": measurements("cpu_temp_c")}
    for key in ("audio_callbacks", "audio_windows", "queue_drops", "audio_xruns", "frames", "read_errors",
                "released", "max_face_tracks", "frames_with_auto_lock", "absolute_av_timestamp_skew_ms_p95"):
        result[key] = summary[key]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline", type=Path)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = output(args.timeline, args.summary)
    encoded = json.dumps(result, indent=2)+"\n"
    args.output.write_text(encoded, encoding="utf-8")
    print(encoded)
