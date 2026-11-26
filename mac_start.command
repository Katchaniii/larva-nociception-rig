#!/bin/bash
# Mac でダブルクリックすると録画の画面が開きます（最初に mac_setup.command を 1 回）。
LR="$HOME/Library/Application Support/LarvaRig"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "$0")"
PY="${NOCI_PYTHON:-$LR/venv/bin/python}"
"$PY" -I update.py
exec "$PY" -I recorder.py "$@"
