"""Render test figures from saved JSON and CSV rather than rerun hardware."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt


def synthetic(path, output):
    rows = json.loads(path.read_text(encoding="utf-8"))["doa"]
    fig, ax = plt.subplots(figsize=(7, 3.7), layout="constrained")
    for channels, style in ((5, "o-"), (6, "s--")):
        selected = [row for row in rows if row["channels"] == channels]
        ax.plot([row["snr_db"] for row in selected], [row["p95_deg"] for row in selected],
                style, label=f"{channels} channels")
    ax.set(title="Synthetic DOA • 720 labelled trials", xlabel="Signal-to-noise ratio (dB)",
           ylabel="P95 absolute angular error (deg)", ylim=(0, None))
    ax.grid(alpha=.25)
    ax.legend(frameon=False)
    fig.savefig(output, dpi=160)
    plt.close(fig)


def performance(path, output):
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    minutes = [float(row["seconds"]) / 60 for row in rows]
    fig, axes = plt.subplots(3, 1, sharex=True, figsize=(8, 6), layout="constrained")
    fig.suptitle("Windows hardware soak")
    for ax, key, scale, label, color in zip(
        axes, ("fps_window", "process_cpu_pct", "process_rss_bytes"), (1, 1, 1024**2),
        ("Camera FPS", "Process CPU (%)", "Process RSS (MiB)"), ("#286677", "#b65c19", "#51438c")
    ):
        x, y = zip(*[(time, float(row[key])/scale) for time, row in zip(minutes, rows) if row[key]])
        ax.plot(x, y, color=color, linewidth=1.2)
        ax.set_ylabel(label)
        ax.grid(alpha=.2)
    axes[-1].set_xlabel("Elapsed time (min)")
    fig.savefig(output, dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    (performance if args.data.suffix == ".csv" else synthetic)(args.data, args.output)
