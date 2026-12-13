#!/usr/bin/env python3
"""Validate and summarize raw rdmsr_bench CSV in TSC ticks."""

import argparse
import csv
import json
from pathlib import Path

from timing import distribution, paired, read_rdmsr


def clock_diagnostics(fields):
    """Show both rate sources. Linux may itself use the CPUID ratio."""
    den, num, crystal = (
        int(fields.get(k, 0)) for k in ("tsc_den", "tsc_num", "crystal_hz")
    )
    clock = {
        "kernel_tsc_hz": int(fields.get("kernel_tsc_khz", 0)) * 1000 or None,
        "cpuid_tsc_hz": crystal * num / den if den and num and crystal else None,
        "batch_aperf_mperf_ratio": None,
    }
    if "aperf_start" in fields:
        aperf = int(fields["aperf_end"]) - int(fields["aperf_start"])
        mperf = int(fields["mperf_end"]) - int(fields["mperf_start"])
        # A backwards or stationary counter could indicate reset or overflow.
        if aperf > 0 and mperf > 0:
            clock["batch_aperf_mperf_ratio"] = aperf / mperf
    return clock


def summarize(path):
    cpu, msr, empty, measured, metadata = read_rdmsr(path)
    stats = paired(measured, empty)
    # The original collector discards 1000 warmups and alternates every pair.
    by_order = {}
    for parity, label in enumerate(("empty_first", "rdmsr_first")):
        if len(empty) > parity:
            by_order[label] = distribution(
                measured[i] - empty[i] for i in range(parity, len(empty), 2)
            )
    return {
        "unit": "TSC ticks",
        "cpu": cpu,
        "msr": hex(msr),
        "samples": len(empty),
        "metadata": metadata,
        "clock": clock_diagnostics(metadata),
        "difference_of_medians": stats["operation"]["median"]
        - stats["baseline"]["median"],
        "paired_difference_by_order": by_order,
        **stats,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--expect", nargs=3, metavar=("CPU", "SAMPLES", "MSR"))
    args = parser.parse_args()
    try:
        stats = summarize(args.csv)
        if args.expect:
            cpu, count, msr = args.expect
            if (stats["cpu"], stats["samples"], stats["msr"]) != (
                int(cpu),
                int(count),
                hex(int(msr, 0)),
            ):
                raise ValueError(
                    "recorded CPU, sample count or MSR differs from the request"
                )
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(2, f"{error}\n")
    if args.json:
        print(json.dumps(stats, indent=2))
        return
    print(
        f"{stats['samples']} samples on CPU {stats['cpu']}, MSR {stats['msr']} in TSC ticks"
    )
    print(f"Core type = {stats['metadata'].get('core_type', 'unavailable')}")
    for name, value in stats["clock"].items():
        print(f"{name} = {value if value is not None else 'unavailable'}")
    for label, key in (
        ("empty_ticks", "baseline"),
        ("rdmsr_ticks", "operation"),
        ("paired_delta", "paired_difference"),
    ):
        print(label, " ".join(f"{k}={v:g}" for k, v in stats[key].items()))
    print(
        f"Negative pairs = {stats['negative_differences']}, zero pairs = {stats['zero_differences']}"
    )
    for order, values in stats["paired_difference_by_order"].items():
        print(f"{order} paired median = {values['median']:g} ({values['count']} pairs)")
    print(
        f"Median RDMSR minus median empty = {stats['difference_of_medians']:g} TSC ticks"
    )
    print("These estimates apply only to this RDMSR sequence.")


if __name__ == "__main__":
    main()
