#!/bin/bash
# The ONLY real execution entry. GNU timeout precedes Python and input checks.
# Usage: launch.sh <grant-not-after-epoch-floor> <sealed-preparation> <fresh-grant>
set -euo pipefail
if [[ $# != 3 || ! $1 =~ ^[0-9]{10}$ || $2 != /* || $3 != /* ]]; then
    printf '%s\n' 'usage: launch.sh <not-after-epoch-floor> <preparation> <grant>' >&2
    exit 64
fi
export HEAT_WINDOW_LAUNCH_WALL="$EPOCHREALTIME"
export HEAT_WINDOW_END_EPOCH="$1"
left=$(( $1 - ${HEAT_WINDOW_LAUNCH_WALL%.*} ))
# Same previously reviewed outer margin: TERM then 5s KILL, both BEFORE end.
# No wait for admission, no retry and no grace after the absolute deadline.
if (( left < 193 || left > 299 )); then exit 65; fi
export HEAT_WINDOW_TERM_EPOCH=$(( $1 - 7 ))
export HEAT_MINMAX_PREPARATION="$2"
export PYTHONDONTWRITEBYTECODE=1
script_dir=${BASH_SOURCE[0]%/*}
if [[ $script_dir == "${BASH_SOURCE[0]}" ]]; then script_dir=.; fi
exec /usr/bin/timeout --signal=TERM --kill-after=5s "$((left-7))s" \
    /bin/bash "$script_dir/launch_inner.sh" "$3"
