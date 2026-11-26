#!/usr/bin/env bash
# Linux での起動。Python は NOCI_PYTHON、無ければこのフォルダーの .venv。
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python_bin="${NOCI_PYTHON:-$project_dir/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
    echo "Python環境がありません: $python_bin（README の Linux の手順で作ってください）" >&2
    exit 1
fi
if [[ $# -eq 0 ]]; then
    set -- recorder.py
fi
native_libs="$(dirname -- "$(dirname -- "$python_bin")")/native-libs"
if [[ -d "$native_libs" ]]; then
    export LD_LIBRARY_PATH="$native_libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
script="$1"
shift
if [[ "$script" != /* ]]; then script="$project_dir/$script"; fi
cd -- "$project_dir"
exec "$python_bin" -I "$script" "$@"
