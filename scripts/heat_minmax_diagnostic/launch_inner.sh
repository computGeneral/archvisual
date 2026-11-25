#!/bin/bash
# Internal only: PATH is supplied by the caller; no environment selection here.
set -euo pipefail
[[ $# == 1 && -n ${HEAT_WINDOW_LAUNCH_WALL:-} && -n ${HEAT_WINDOW_END_EPOCH:-} && -n ${HEAT_WINDOW_TERM_EPOCH:-} ]] || exit 64
script_dir=${BASH_SOURCE[0]%/*}
if [[ $script_dir == "${BASH_SOURCE[0]}" ]]; then script_dir=.; fi
exec python3 -B "$script_dir/run_window.py" --execute-approved-window --grant "$1"
