#!/usr/bin/env bash
# Manual preparation on a dedicated native host. No benchmark calls this script.
# Usage: bash prep.sh --check [--cpu N]    (read-only, no sudo)
#        sudo bash prep.sh [--cpu N] [--no-smt] [--unload-kvm] [--no-aslr]
# The second form changes the governor and turbo policy system-wide. Explicit
# options also change SMT, unload KVM, or disable ASLR, respectively.
# No automatic rollback. Neither form establishes VMX ownership or clock stability.
set -euo pipefail
cpu=3
check=0
unload=0
no_smt=0
no_aslr=0
while (( $# )); do
    case "$1" in
        --cpu)
            [[ ${2-} =~ ^(0|[1-9][0-9]*)$ ]] || { echo "Expected --cpu N" >&2; exit 2; }
            cpu=$2
            shift 2 ;;
        --check) check=1; shift ;;
        --unload-kvm) unload=1; shift ;;
        --no-smt) no_smt=1; shift ;;
        --no-aslr) no_aslr=1; shift ;;
        -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
    esac
done

inspect=(python3 "$(dirname "$0")/host.py" --cpu "$cpu" --vmx)
if (( check )); then
    if (( unload || no_smt || no_aslr )); then
        echo "--check cannot be combined with host changes" >&2
        exit 2
    fi
    exec "${inspect[@]}"
fi
if (( EUID != 0 )); then
    echo "Use --check for a read-only snapshot. Manual changes require root." >&2
    exit 1
fi
"${inspect[@]}" > /dev/null
root=/sys/devices/system/cpu
target=$root/cpu$cpu

set_checked() {
    if ! printf '%s\n' "$2" > "$1" || [[ $(cat "$1") != "$2" ]]; then
        echo "Could not verify $1 = $2" >&2
        exit 1
    fi
}

if (( no_smt )); then
    set_checked "$root/smt/control" off
    # The selected logical CPU may just have gone offline.
    "${inspect[@]}" > /dev/null
fi
cpupower -c all frequency-set -g performance
if [[ $(cat "$target/cpufreq/scaling_governor") != performance ]]; then
    echo "Failed to verify governor for CPU $cpu" >&2
    exit 1
fi
if [[ -w $root/intel_pstate/no_turbo ]]; then
    set_checked "$root/intel_pstate/no_turbo" 1
else
    echo "Turbo policy unavailable, verify manually" >&2
fi
if (( no_aslr )); then
    set_checked /proc/sys/kernel/randomize_va_space 0
fi
if (( unload )) && [[ -d /sys/module/kvm_intel ]]; then
    modprobe -r kvm_intel kvm
fi
if [[ -d /sys/module/kvm_intel ]]; then
    echo "kvm_intel present. Do not start a custom VMX collector." >&2
fi

log_dir=${LOG_DIR:-$PWD/prep-logs}
mkdir -p -- "$log_dir"
log=$(mktemp "$log_dir/prep-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXXXX.json")
"${inspect[@]}" > "$log"
if [[ -n ${SUDO_USER:-} ]]; then
    chown -- "$SUDO_USER:" "$log"
fi
echo "Snapshot for CPU $cpu saved in $log"
echo "Verify isolation, SMT, effective frequency and VMX ownership separately."
