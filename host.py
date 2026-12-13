#!/usr/bin/env python3
"""Read Linux state for the requested CPU without changing host settings."""

import argparse
import datetime
import json
import platform
from pathlib import Path


CPU_ROOT = Path("/sys/devices/system/cpu")


def optional(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


def contains_cpu(cpulist, cpu):
    if cpulist is None:
        return None
    for item in cpulist.split(","):
        if item:
            lo, _, hi = item.partition("-")
            if int(lo) <= cpu <= int(hi or lo):
                return True
    return False


def cpu_info(cpu, text):
    for block in text.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, sep, value = line.partition(":")
            if sep:
                fields[key.strip()] = value.strip()
        if fields.get("processor") == str(cpu):
            return fields
    raise ValueError(f"CPU {cpu} missing from /proc/cpuinfo or offline")


def snapshot(cpu):
    info = cpu_info(cpu, Path("/proc/cpuinfo").read_text())
    target = CPU_ROOT / f"cpu{cpu}"
    isolated = optional(CPU_ROOT / "isolated")
    online = optional(CPU_ROOT / "online")
    siblings = optional(target / "topology/thread_siblings_list")
    # Preserve raw /proc/stat CPU times. A sibling merely being online does
    # not imply it was busy, or idle, during a sample.
    cpu_times = {}
    for line in Path("/proc/stat").read_text().splitlines():
        label = line.split()[0]
        if label.startswith("cpu") and label[3:].isdigit():
            n = int(label[3:])
            if n == cpu or contains_cpu(siblings, n):
                cpu_times[label] = line.split()[1:]
    return {
        "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "kernel": platform.release(),
        "cpu": cpu,
        "identity": {
            key: info.get(key)
            for key in (
                "vendor_id",
                "model name",
                "cpu family",
                "model",
                "stepping",
                "microcode",
                "physical id",
                "core id",
                "flags",
                "vmx flags",
            )
        },
        "online_cpus": online,
        "online": contains_cpu(online, cpu),
        "isolated": contains_cpu(isolated, cpu),
        "thread_siblings_list": siblings,
        "cpu_times": cpu_times,
        "smt": optional(CPU_ROOT / "smt/control"),
        "no_turbo": optional(CPU_ROOT / "intel_pstate/no_turbo"),
        "kvm_intel_present": Path("/sys/module/kvm_intel").is_dir(),
        "aslr": optional(Path("/proc/sys/kernel/randomize_va_space")),
        "nmi_watchdog": optional(Path("/proc/sys/kernel/nmi_watchdog")),
        "perf_event_paranoid": optional(Path("/proc/sys/kernel/perf_event_paranoid")),
        "clocksource": optional(
            Path("/sys/devices/system/clocksource/clocksource0/current_clocksource")
        ),
        "cpu_state": {
            name: optional(target / name)
            for name in (
                "cpufreq/scaling_driver",
                "cpufreq/scaling_governor",
                "cpufreq/scaling_cur_freq",
                "cpufreq/scaling_min_freq",
                "cpufreq/scaling_max_freq",
                "thermal_throttle/core_throttle_count",
                "thermal_throttle/package_throttle_count",
            )
        },
    }


def check_host(state, vmx=False):
    identity = state["identity"]
    flags = set((identity.get("flags") or "").split())
    if "hypervisor" in flags or "microsoft" in state["kernel"].lower():
        raise ValueError("virtualized host or WSL detected, use bare-metal Linux")
    if identity["vendor_id"] != "GenuineIntel" or not state["online"]:
        raise ValueError("an online Intel CPU is required")
    required = {"tsc", "msr", "constant_tsc", "nonstop_tsc"}
    if vmx:
        required.add("vmx")
    if required - flags:
        raise ValueError(f"CPU {state['cpu']} missing flags {sorted(required - flags)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument(
        "--vmx", action="store_true", help="also require the vmx CPU flag"
    )
    args = parser.parse_args()
    try:
        state = snapshot(args.cpu)
        print(json.dumps(state, indent=2))
        check_host(state, args.vmx)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Host check failed: {error}\n")


if __name__ == "__main__":
    main()
