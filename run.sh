#!/usr/bin/env bash
# Legacy RDMSR only. Keep file creation and analysis under the caller's UID.
set -euo pipefail
cd "$(dirname "$0")"
cpu=${1:-3}
samples=${2:-10000}
msr=${3:-0xe8}
if (( $# > 3 )) || ! [[ $cpu =~ ^(0|[1-9][0-9]*)$ &&
                       $samples =~ ^[1-9][0-9]{0,6}$ && $samples -le 1000000 &&
                       ${msr,,} =~ ^(0xe8|0xe7|0x10|232|231|16)$ ]]; then
    echo "Usage: bash run.sh [cpu [samples (1-1000000) [0xe8|0xe7|0x10]]]" >&2
    exit 2
fi

before=$(python3 host.py --cpu "$cpu")
module=./build/rdmsr_bench.ko
[[ -f "$module" ]] || { echo "Build $module first with make" >&2; exit 1; }
mkdir -p results
partial=$(mktemp "results/rdmsr-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX.csv.partial")
base=${partial%.csv.partial}
echo "Run prefix: $base"
echo "$before" > "$base.before.json"
{
    printf 'bash run.sh %q %q %q\n' "$cpu" "$samples" "$msr"
    git rev-parse HEAD || echo "unknown revision"
    git status --short --untracked-files=normal || echo "unknown working tree"
    sha256sum "$module" rdmsr_bench.c run.sh host.py summarize.py timing.py
} > "$base.provenance"

sudo insmod "$module" cpu="$cpu" samples="$samples" msr="$msr"
trap 'sudo rmmod rdmsr_bench' EXIT
after_status=0
python3 host.py --cpu "$cpu" > "$base.after.json" || after_status=$?
# shellcheck disable=SC2024
sudo cat /proc/rdmsr_bench > "$partial"
trap - EXIT
sudo rmmod rdmsr_bench
(( after_status == 0 )) || exit "$after_status"
python3 summarize.py "$partial" --expect "$cpu" "$samples" "$msr"
mv -- "$partial" "$base.csv"
sha256sum "$base.csv" "$base.before.json" "$base.after.json" "$base.provenance" > "$base.sha256"
echo "Raw samples: $base.csv"
