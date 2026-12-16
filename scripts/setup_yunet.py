"""Install the pinned OpenCV Zoo YuNet model into this workspace."""

from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

URL = ("https://huggingface.co/opencv/opencv_zoo/resolve/39a1451/"
       "models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
DIGEST = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"


def main():
    path = Path(__file__).resolve().parents[1] / "models" / "face_detection_yunet_2023mar.onnx"
    if path.exists() and sha256(path.read_bytes()).hexdigest() == DIGEST:
        print(f"Verified {path}")
        return
    with urlopen(URL, timeout=30) as response:
        contents = response.read(1_000_000)
    if sha256(contents).hexdigest() != DIGEST:
        raise RuntimeError("YuNet checksum mismatch")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".download")
    temporary.write_bytes(contents)
    temporary.replace(path)
    print(f"Installed and verified {path}")


if __name__ == "__main__":
    main()
