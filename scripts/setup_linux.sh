#!/usr/bin/env sh
# Requires Python 3.10+, python3-venv, PortAudio and a local V4L2 backend.
set -eu
cd "$(dirname "$0")/.."
conference_python="${CONFERENCE_PYTHON:-python3}"
"$conference_python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else "Use Python 3.10 or newer. Set CONFERENCE_PYTHON to the system interpreter path.")'
"$conference_python" -m venv .venv
.venv/bin/python -m pip install -r requirements-conference.txt
.venv/bin/python scripts/setup_yunet.py
if [ ! -f models/speech_gate.json ]; then
    PYTHONPATH=python .venv/bin/python -m conference.vad
fi
