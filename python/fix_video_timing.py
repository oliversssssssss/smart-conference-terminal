"""Re-encode an existing capture using its measured average frame rate.

This corrects average playback duration only; per-frame timing is not preserved.
The original file is retained and the destination must not already exist.
"""
import argparse
from pathlib import Path
import cv2

parser = argparse.ArgumentParser()
parser.add_argument('source', type=Path)
parser.add_argument('destination', type=Path)
parser.add_argument('--fps', type=float, required=True)
args = parser.parse_args()
if args.destination.exists() or args.fps <= 0:
    raise SystemExit('Destination exists or fps is invalid')
cap = cv2.VideoCapture(str(args.source))
if not cap.isOpened():
    raise SystemExit('Input could not be opened')
width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
writer = cv2.VideoWriter(str(args.destination), cv2.VideoWriter_fourcc(*'mp4v'), args.fps, (width, height))
if not writer.isOpened():
    cap.release()
    raise SystemExit('Output could not be opened')
count = 0
try:
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        writer.write(frame)
        count += 1
finally:
    writer.release(); cap.release()
print(f'frames={count} playback_fps={args.fps} estimated_duration={count/args.fps:.3f}s')
