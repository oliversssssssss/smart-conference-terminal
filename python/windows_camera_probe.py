"""Enumerate DirectShow cameras and perform a bounded real capture with preview."""
import argparse
import time
from pathlib import Path
import cv2
from pygrabber.dshow_graph import FilterGraph

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results' / 'camera'

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--index', type=int, default=0)
    parser.add_argument('--duration', type=float, default=10)
    parser.add_argument('--mjpeg', action='store_true', help='request MJPEG from the camera')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    lines = []
    log_path = OUT / 'camera_info.txt'
    if log_path.exists():
        log_path = OUT / f'camera_info_{time.strftime("%Y%m%d_%H%M%S")}.txt'
    def note(text):
        print(text, flush=True); lines.append(str(text))
        log_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    graph = FilterGraph()
    names = graph.get_input_devices()
    note(f'DirectShow devices: {names}')
    for i, name in enumerate(names):
        try:
            g = FilterGraph(); g.add_video_input_device(i)
            note(f'[{i}] {name} reported formats (fps ranges as reported by pygrabber): {g.get_input_device().get_formats()}')
            g.remove_all_filters_but_video_source(); del g
        except Exception as e:
            note(f'[{i}] format enumeration failed: {e!r}')
    del graph
    if args.index < 0 or args.index >= len(names):
        note('BLOCKED: selected DirectShow device index does not exist'); return
    note(f'Selected index={args.index}, name={names[args.index]}; industrial model identity not verified by name alone.')
    cap = cv2.VideoCapture(args.index, cv2.CAP_DSHOW)
    writer = None
    try:
        if not cap.isOpened():
            note('FAIL: camera open failed'); return
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280); cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720); cap.set(cv2.CAP_PROP_FPS, 30)
        if args.mjpeg:
            note(f'MJPEG request accepted={cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))}')
        note(f'Negotiated width={cap.get(cv2.CAP_PROP_FRAME_WIDTH)} height={cap.get(cv2.CAP_PROP_FRAME_HEIGHT)} reported_fps={cap.get(cv2.CAP_PROP_FPS)} fourcc={int(cap.get(cv2.CAP_PROP_FOURCC)):#010x}')
        ok, frame = cap.read()
        if not ok or frame is None:
            note('FAIL: no first frame'); return
        snap = OUT / 'camera_snapshot.jpg'; video = OUT / 'camera_test.mp4'
        if snap.exists() or video.exists():
            suffix = time.strftime('%Y%m%d_%H%M%S'); snap = OUT / f'camera_snapshot_{suffix}.jpg'; video = OUT / f'camera_test_{suffix}.mp4'
        if not cv2.imwrite(str(snap), frame):
            note('FAIL: snapshot write failed'); return
        h, w = frame.shape[:2]
        writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'mp4v'), 30.0, (w, h))
        if not writer.isOpened():
            note('FAIL: MP4 encoder open failed'); return
        start = time.monotonic(); n = 0; failures = 0; preview = False
        while time.monotonic() - start < args.duration:
            ok, frame = cap.read()
            if not ok or frame is None:
                failures += 1; continue
            writer.write(frame); n += 1
            try:
                cv2.imshow('EE401FZ camera test - press Q to stop', frame); preview = True
                if cv2.waitKey(1) & 0xFF == ord('q'): break
            except cv2.error as exc:
                note(f'Preview error: {exc!r}'); break
        elapsed = time.monotonic() - start
        note(f'Captured frames={n}, elapsed_s={elapsed:.3f}, measured_fps={n/elapsed if elapsed else 0:.3f}, read_failures={failures}')
        note('Driver dropped-frame count unavailable; read failures do not measure all dropped frames. MP4 uses fixed 30 fps playback timestamps.')
        note(f'Preview window invoked={preview}; file={video}; snapshot={snap}')
    finally:
        if writer is not None: writer.release()
        cap.release(); cv2.destroyAllWindows()

if __name__ == '__main__': main()
