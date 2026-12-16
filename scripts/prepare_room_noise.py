"""Cache a small, fold-balanced ESC-50 subset for speech-gate training."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
from urllib.request import urlopen

REVISION = "33c8ce9eb2cf0b1c2f8bcf322eb349b6be34dbb6"
SOURCE = f"https://raw.githubusercontent.com/karolpiczak/ESC-50/{REVISION}"
CACHE = Path("artifacts/datasets/esc50_room")
CATEGORIES = ("clock_tick", "door_wood_knock", "keyboard_typing", "mouse_click",
              "rain", "vacuum_cleaner", "washing_machine")


def fetch(relative, target):
    if target.is_file():
        return
    for attempt in range(3):
        try:
            with urlopen(f"{SOURCE}/{relative}", timeout=18) as response:
                data = response.read(2_000_000)
            if target.suffix == ".wav" and not data.startswith(b"RIFF"):
                raise ValueError(f"Unexpected audio format for {relative}")
            partial = target.with_suffix(".part")
            partial.write_bytes(data)
            partial.replace(target)
            return
        except (OSError, ValueError):
            if attempt == 2:
                raise


def selection(cache):
    with (cache / "esc50.csv").open(encoding="utf-8", newline="") as stream:
        rows = sorted(csv.DictReader(stream), key=lambda row: row["filename"])
    selected = [row for fold in range(1, 6) for category in CATEGORIES
                for row in [item for item in rows
                            if int(item["fold"]) == fold and item["category"] == category][:2]]
    if len(selected) != 70:
        raise RuntimeError(f"Expected 70 noise clips, found {len(selected)}")
    return selected


def prepare(cache):
    cache.mkdir(parents=True, exist_ok=True)
    fetch("meta/esc50.csv", cache / "esc50.csv")
    rows = selection(cache)

    def fetch_clip(row):
        name = row["filename"]
        fetch("audio/" + name, cache / name)

    with ThreadPoolExecutor(max_workers=8) as workers:
        list(workers.map(fetch_clip, rows))
    print(f"ESC-50 {REVISION}, {len(rows)} clips from five source-disjoint folds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=CACHE)
    prepare(parser.parse_args().cache)
