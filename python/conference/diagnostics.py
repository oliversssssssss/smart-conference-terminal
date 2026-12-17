"""Run bounded real hardware probes or analyze previously recorded evidence."""

import argparse
import csv
import json
import logging
from pathlib import Path
import shutil
import subprocess
import time

import cv2
import numpy as np
from scipy.io import wavfile

from .core import DEFAULT_CHANNELS, Tracker, parse_channels
from .av04 import Array, localizer, read_layout
from .focus import Screen
from .analysis import TRACE_FIELDS, direction_row, pcm_statistics
from .devices import Vision, camera_choices, select_camera
from .runtime import Engine, MODELS, Presentation, load_calibration, save_calibration
from .vad import Gate


def process_stats():
    try:
        import psutil
    except ImportError:
        return lambda: {}
    process = psutil.Process()
    process.cpu_percent()
    temperatures = getattr(psutil, "sensors_temperatures", lambda: {})

    def read():
        temp = temperatures()
        cpu = next((sensor.current for group in ("cpu_thermal", "cpu-thermal", "coretemp", "k10temp")
                    for sensor in temp.get(group, ()) if sensor.current is not None), None)
        return {"process_cpu_pct": process.cpu_percent(), "process_rss_bytes": process.memory_info().rss,
                "cpu_temp_c": cpu}

    return read


def pi_throttling():
    command = shutil.which("vcgencmd")
    if command is None:
        return None
    try:
        return subprocess.run([command, "get_throttled"], check=True, capture_output=True,
                              text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        return str(error)


def live(args):
    choices = [] if args.audio_only else camera_choices()
    source = args.camera_path or args.camera_index
    if source is None and not args.audio_only:
        source = select_camera(choices, args.camera_name)
    channels = args.channels
    positions = read_layout(args.geometry)
    engine = Engine(source, not args.no_rotate, args.mic_name, args.mic_index,
                    channels=channels, positions=positions, use_gate=args.gate, native_path=args.native,
                    video_enabled=not args.audio_only)
    output = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    timeline = output.with_suffix(".jsonl")
    performance = output.with_suffix(".csv")
    process = process_stats()
    cv2.setNumThreads(2)
    if isinstance(positions, Array):
        mapping = Screen.load(args.calibration) if args.calibration else Screen()
    else:
        mapping = load_calibration(args.calibration, not args.no_rotate) if args.calibration else None
    presentation = Presentation(mapping)
    presentation.mode, presentation.allow_provisional = "auto", args.provisional
    updates = locks = 0
    skew = []
    last = None
    started = time.monotonic()
    next_record = started
    last_audio = None
    direction_windows = valid_directions = valid_vectors = 0
    throttled_before = pi_throttling()
    engine.start()
    try:
        with (timeline.open("w", encoding="utf-8") as stream,
              performance.open("w", encoding="utf-8", newline="") as table,
              output.with_suffix(".directions.csv").open("w", encoding="utf-8", newline="") as directions):
            trace = csv.DictWriter(directions, fieldnames=TRACE_FIELDS)
            trace.writeheader()
            fields = ["seconds", "process_cpu_pct", "process_rss_bytes", "cpu_temp_c", "fps_window",
                      "audio_callbacks", "queue_drops", "audio_xruns", "read_errors", "frames"]
            writer = csv.DictWriter(table, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            while time.monotonic()-started < args.seconds and engine.active():
                audio = engine.audio
                if audio is not None and audio.direction.timestamp != last_audio:
                    last_audio = audio.direction.timestamp
                    trace.writerow(direction_row(audio.direction, last_audio-started))
                    direction_windows += 1
                    valid_directions += audio.direction.angle is not None
                    valid_vectors += audio.direction.uv is not None
                video = engine.video
                if video is not None and video.time != last:
                    last = video.time
                    presentation.update(video, engine.audio_near(last))
                    updates += 1
                    locks += presentation.target is not None
                    if presentation.skew_ms is not None:
                        skew.append(abs(presentation.skew_ms))
                now = time.monotonic()
                if now >= next_record:
                    measures = {"seconds": now-started, **process(), **engine.metrics()}
                    stream.write(json.dumps(measures, ensure_ascii=False)+"\n")
                    stream.flush()
                    writer.writerow(measures)
                    table.flush()
                    next_record = now + min(5, max(.5, args.seconds/5))
                time.sleep(.012)
    finally:
        elapsed = time.monotonic()-started
        engine.stop()
        released = engine.join()
        complete = (released and elapsed >= args.seconds and engine.audio_windows > 0
                    and engine.audio_state == "已停止"
                    and (args.audio_only or (engine.frames > 0 and engine.video_state == "已停止")))
        result = {"planned_seconds": args.seconds, "elapsed_seconds": elapsed,
                  "camera_choices": choices, "released": released, "fusion_updates": updates,
                  "complete": complete, "pi_throttled_before": throttled_before,
                  "pi_throttled_after": pi_throttling(),
                  "active_channels": channels, "measured_calibration": presentation.calibration.measured,
                  "observed_direction_windows": direction_windows, "valid_direction_windows": valid_directions,
                  "accepted_uv_windows": valid_vectors,
                  "provisional_follow": presentation.allow_provisional,
                  "frames_with_auto_lock": locks,
                  "absolute_av_timestamp_skew_ms_p95": float(np.percentile(skew, 95)) if skew else None,
                  **engine.metrics()}
        write(output, result)
    return 0 if complete else 1


def replay(args):
    result = {}
    if args.wav:
        rate, pcm = wavfile.read(args.wav)
        if rate != 48000 or pcm.ndim != 2 or pcm.shape[1] != 8 or pcm.dtype != np.int16:
            raise ValueError("Expected 8ch 48 kHz int16 WAV")
        gate = Gate.load(MODELS / "speech_gate.json")
        positions = read_layout(args.geometry)
        raw, gated = localizer(positions, args.channels), localizer(positions, args.channels, gate=gate)
        windows = [pcm[i:i+2048] for i in range(0, len(pcm)-2047, 2880)]
        estimates = [raw.analyze(block, timestamp=i*.06) for i, block in enumerate(windows)]
        gated_estimates = [gated.analyze(block) for block in windows]
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.with_suffix(".directions.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=TRACE_FIELDS)
            writer.writeheader()
            writer.writerows(direction_row(item, item.timestamp) for item in estimates)
        result["wav"] = {"file": str(args.wav), **pcm_statistics(pcm), "active_channels": list(args.channels),
                         "voice_gate": {"features": gate.feature_set, "threshold": gate.threshold},
                         "geometry_source": str(args.geometry) if args.geometry else "provisional_default",
                         "windows": len(windows),
                         "accepted_uv_windows": sum(item.uv is not None for item in estimates),
                         "angles_without_gate": sum(item.angle is not None for item in estimates),
                         "angles_with_gate": sum(item.angle is not None for item in gated_estimates)}
    if args.video:
        capture = cv2.VideoCapture(str(args.video))
        if not capture.isOpened():
            capture.release()
            raise RuntimeError(f"Cannot open {args.video}")
        fps = capture.get(cv2.CAP_PROP_FPS) or 30
        frames = with_face = max_tracks = 0
        try:
            vision, tracker = Vision(MODELS / "face_detection_yunet_2023mar.onnx"), Tracker()
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                if not args.no_rotate:
                    frame = cv2.rotate(frame, cv2.ROTATE_180)
                boxes = vision.detect(frame)
                tracks = tracker.update(boxes, frames/fps)
                frames += 1
                with_face += bool(boxes)
                max_tracks = max(max_tracks, len(tracks))
        finally:
            capture.release()
        if not frames:
            raise RuntimeError(f"No decoded frames in {args.video}")
        result["video"] = {"file": str(args.video), "frames": frames, "fps_metadata": fps,
                           "detection_positive_frames": with_face, "max_tracks": max_tracks,
                           "rotated_180": not args.no_rotate}
    write(args.output, result)
    return 0


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)
    path.write_text(encoded + "\n", encoding="utf-8")
    print(encoded)


def calibration(args):
    with args.csv.open(encoding="utf-8-sig", newline="") as stream:
        samples = [(float(row["angle_deg"]), float(row["image_x"])) for row in csv.DictReader(stream)]
    model = save_calibration(args.output, samples, not args.no_rotate)
    validation = []
    for i in range(1, len(model.angles)-1):
        points = list(zip(model.angles, model.image_x))
        angle, x = points.pop(i)
        if len(points) >= 4:
            model_i = Calibration.fit(points)
            validation.append(abs(model_i.x(angle) - x))
    print(json.dumps({"fit_points": len(samples), "leave_one_out_interior": len(validation),
                      "mean_abs_error_norm_x": float(np.mean(validation)) if validation else None}))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    probe = commands.add_parser("live")
    probe.add_argument("--seconds", type=float, default=30)
    probe.add_argument("--camera-name", default="USB Camera")
    selection = probe.add_mutually_exclusive_group()
    selection.add_argument("--camera-index", type=int)
    selection.add_argument("--camera-path")
    probe.add_argument("--mic-name", default="MicArray")
    probe.add_argument("--mic-index", type=int)
    probe.add_argument("--gate", action="store_true")
    probe.add_argument("--native", type=Path, help="CMake-built ee401_srp shared library")
    probe.add_argument("--calibration", type=Path)
    probe.add_argument("--geometry", type=Path, help="AV04 profile or legacy six [x_m,y_m] pairs in PCM order")
    probe.add_argument("--channels", type=parse_channels, default=DEFAULT_CHANNELS)
    probe.add_argument("--audio-only", action="store_true")
    probe.add_argument("--provisional", action="store_true")
    probe.set_defaults(run=live)
    existing = commands.add_parser("replay")
    existing.add_argument("--wav", type=Path)
    existing.add_argument("--video", type=Path)
    existing.add_argument("--channels", type=parse_channels, default=DEFAULT_CHANNELS)
    existing.add_argument("--geometry", type=Path)
    existing.set_defaults(run=replay)
    fit = commands.add_parser("calibrate")
    fit.add_argument("csv", type=Path)
    fit.set_defaults(run=calibration)
    for command in (probe, existing, fit):
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--no-rotate", action="store_true")
    args = parser.parse_args()
    if args.command == "live" and (not np.isfinite(args.seconds) or args.seconds <= 0):
        parser.error("--seconds must be positive")
    if args.command == "replay" and not (args.wav or args.video):
        parser.error("provide --wav or --video")
    logging.basicConfig(level=logging.INFO)
    cv2.setNumThreads(2)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
