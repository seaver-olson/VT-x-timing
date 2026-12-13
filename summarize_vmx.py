#!/usr/bin/env python3
"""Validate one VMX JSONL run and summarize its observations. Never fit gem5."""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from timing import distribution, paired


# One homogeneous fixture per run. VMCALL is a trigger within an entry case.
STATES = {
    "vmxon": {"outside"},
    "vmxoff": {"root"},
    "vmclear": {"inactive", "active-other", "current"},
    "vmptrld": {"no-current", "reload", "switch"},
    "vmptrst": {"current", "no-current"},
    "vmread": {"current"},
    "vmwrite": {"current"},
    "invept": {"root"},
    "invvpid": {"root"},
    "vmlaunch": {"clear"},
    "vmresume": {"launched"},
}
ENTRY = {"vmlaunch", "vmresume"}
# Basic reason and length for the unprefixed instruction in the fixed payload.
TRIGGERS = {
    "vmcall": (18, 3),
    "cpuid": (10, 2),
    "hlt": (12, 1),
    "cr3_load": (28, 3),  # MOV from RAX, no CR3 targets
    "ept_read": (48, None),  # Ordinary denied data read has no defined exit length.
}
FAILURES = {
    "vmfail_valid",
    "vmfail_invalid",
    "entry_failure",
    "unexpected_exit",
    "fault",
    "migration",
    "bad_result",
    "rejected",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(items):
    obj = {}
    for key, value in items:
        require(key not in obj, f"duplicate key {key}")
        obj[key] = value
    return obj


def invalid_constant(value):
    raise ValueError(f"invalid JSON constant {value}")


def integer(value, name, bits=64):
    # JSON booleans compare equal to 0 and 1 in Python.
    require(type(value) is int and 0 <= value < 1 << bits, f"invalid {name}")
    return value


def number(obj, key, bits=64):
    return integer(obj.get(key), key, bits)


def label(obj, key):
    value = obj.get(key)
    require(isinstance(value, str) and value.strip(), f"missing or invalid {key}")
    return value


def check_metadata(meta):
    require(meta.get("schema") == "vmx-v1", "expected schema vmx-v1")
    require(meta.get("units") == "tsc_ticks", "expected tsc_ticks")
    require(label(meta, "source") in {"bare-metal", "synthetic"}, "invalid source")
    require(label(meta, "role") in {"pilot", "train", "holdout"}, "invalid role")
    for key in (
        "session",
        "command",
        "kernel",
        "model",
        "microcode",
        "sibling_state",
        "fixture",
        "cache_state",
        "bracket",
        "tsc_source",
    ):
        label(meta, key)
    for key in ("benchmark_revision", "gem5_revision"):
        require(re.fullmatch("[0-9a-f]{40}", label(meta, key)), f"invalid {key}")
    for key in ("binary_sha256", "fixture_sha256"):
        require(re.fullmatch("[0-9a-f]{64}", label(meta, key)), f"invalid {key}")
    number(meta, "cpu", 32)
    number(meta, "cpuid_signature", 32)
    core = number(meta, "core_type", 8)
    if "12900K" in meta["model"].upper():
        require(core == 0x40, "12900K profile requires CPUID.1AH P-core evidence")
    require(meta.get("invariant_tsc") is True, "invariant TSC required")
    require(number(meta, "tsc_hz") > 0, "missing TSC frequency")
    require(number(meta, "attempts") > 0, "no attempts")
    require(
        number(meta, "batch_size") == 1,
        "use a separate throughput experiment for batches",
    )
    number(meta, "warmup")
    require(number(meta, "vmx_basic") > 0, "missing IA32_VMX_BASIC")
    case = label(meta, "case")
    require(
        case in STATES, "expected an instruction or entry case, not a standalone exit"
    )
    require(label(meta, "state") in STATES[case], f"incorrect {case} state")
    if case in ENTRY:
        check_transition(meta)
    else:
        label(meta, "postcheck")
        require(
            "trigger" not in meta and "markers" not in meta, "mixed measurement paths"
        )
        if case in ("vmread", "vmwrite"):
            require(label(meta, "operand") in {"reg", "mem"}, "invalid operand")
            field = number(meta, "field", 15)
            require(not field & (1 << 12), "reserved VMCS encoding bit")
            require(not field & 1 or field >> 13 == 1, "invalid VMCS high-half access")
        if case in ("invept", "invvpid"):
            capability = number(meta, "ept_vpid_cap")
            kind = number(meta, "type")
            if case == "invept":
                supported = (
                    kind in (1, 2)
                    and capability & (1 << 20)
                    and capability & (1 << (24 + kind))
                )
            else:
                supported = (
                    kind in range(4)
                    and capability & (1 << 32)
                    and capability & (1 << (40 + kind))
                )
            require(supported, f"unsupported {case} type")
            label(meta, "descriptor")
    return case


def check_transition(meta):
    require("postcheck" not in meta, "mixed measurement paths")
    trigger = label(meta, "trigger")
    require(trigger in TRIGGERS, "unsupported exit trigger")
    number(meta, "trigger_rip")
    mode = label(meta, "markers")
    require(mode in {"host", "split"}, "invalid marker mode")
    for key in (
        "pin",
        "entry",
        "exit",
        "entry_load_count",
        "exit_store_count",
        "exit_load_count",
    ):
        number(meta, key, 32)
    require(
        meta["entry"] & (1 << 9) and meta["exit"] & (1 << 9),
        "expected 64-bit guest and host",
    )
    primary = number(meta, "primary", 32)
    secondary = number(meta, "secondary", 32)
    require(primary & (1 << 31) or not secondary, "inactive secondary controls")
    if trigger == "hlt":
        require(primary & (1 << 7), "HLT exiting is disabled")
    if trigger == "cr3_load":
        require(
            primary & (1 << 15) and number(meta, "cr3_target_count") == 0,
            "expected CR3-load exiting and no target exceptions",
        )
    if trigger == "ept_read":
        require(secondary & (1 << 1), "EPT is disabled")
        number(meta, "expected_gpa")
        number(meta, "expected_gla")
    label(meta, "paging")
    if secondary & (1 << 1):
        label(meta, "ept")
    if secondary & (1 << 5):
        require(number(meta, "vpid", 16) != 0, "VPID zero")
    offset = number(meta, "tsc_offset")
    if secondary & (1 << 25):
        number(meta, "tsc_multiplier")
    if mode == "split":
        require(meta.get("common_tsc_verified") is True, "unverified guest TSC domain")
        require(not primary & (1 << 12), "guest RDTSC exits")
        require(offset == 0 and not secondary & (1 << 25), "offset/scaled guest TSC")


def markers(row, key, count):
    values = row.get(key)
    require(
        isinstance(values, list) and len(values) == count,
        f"expected {count} {key} timestamps",
    )
    for value in values:
        integer(value, key)
    require(
        all(a < b for a, b in zip(values, values[1:])), f"unordered {key} timestamps"
    )
    return values


def check_pair(meta, row, data):
    require(not number(row, "rflags") & 0x41, "VMfail flags on successful sample")
    require(number(row, "expected") == number(row, "observed"), "postcheck mismatch")
    if meta["case"] in {"vmread", "vmwrite"}:
        field = meta["field"]
        bits = 32 if field & 1 else (16, 64, 32, 64)[field >> 13]
        number(row, "observed", bits)
    elif meta["case"] == "vmptrst":
        pointer = row["observed"]
        if meta["state"] == "no-current":
            require(pointer == (1 << 64) - 1, "expected invalid VMCS pointer")
        else:
            require(pointer & 0xFFF == 0, "unaligned current VMCS pointer")
    start, end = markers(row, "operation", 2)
    b0, b1 = markers(row, "baseline", 2)
    require(end < b0 or b1 < start, "overlapping brackets")
    data["operation"].append(end - start)
    data["baseline"].append(b1 - b0)
    order = "operation_first" if end < b0 else "baseline_first"
    data[order].append((end - start) - (b1 - b0))
    return min(start, b0), max(end, b1)


def check_path(meta, row, data):
    reason, length = TRIGGERS[meta["trigger"]]
    # Check the entire raw reason for the plain fixture, including entry-failure bit 31.
    require(number(row, "exit_reason", 32) == reason, "wrong exit or failed entry")
    if length is not None:
        require(number(row, "exit_length") == length, "wrong exit instruction length")
    if meta["trigger"] == "cr3_load":
        require(number(row, "qualification") & 0xF7F == 3, "expected MOV RAX to CR3")
    if meta["trigger"] == "ept_read":
        # Bits 7 and 8 require a valid GLA and a final access, not a page walk.
        # Require a data read with EPT read permission absent (bits 3:0).
        require(number(row, "qualification") & 0x18F == 0x181, "wrong EPT access")
        require(
            number(row, "gpa") == meta["expected_gpa"]
            and number(row, "gla") == meta["expected_gla"],
            "wrong EPT address",
        )
    require(number(row, "guest_rip") == meta["trigger_rip"], "wrong exit RIP")
    require(
        number(row, "guest_token") == row["sample"] + 1, "missing or stale guest marker"
    )
    split = meta["markers"] == "split"
    ts = markers(row, "timestamps", 4 if split else 2)
    data["round_trip"].append(ts[-1] - ts[0])
    if split:
        data["host_to_guest_marker"].append(ts[1] - ts[0])
        data["guest_payload"].append(ts[2] - ts[1])
        data["guest_to_host_marker"].append(ts[3] - ts[2])
    return ts[0], ts[-1]


def check_attempt(meta, row, index, counts, data, previous):
    require(number(row, "sample") == index, f"expected sample {index}")
    require(not meta.keys() & row.keys(), "per-sample override of run metadata")
    status = label(row, "status")
    counts[status] += 1
    if status != "ok":
        require(status in FAILURES, "unknown attempt status")
        label(row, "detail")
        if status in {"vmfail_valid", "vmfail_invalid"}:
            expected_flags = 0x40 if status == "vmfail_valid" else 1
            require(
                number(row, "rflags") & 0x41 == expected_flags,
                "inconsistent VMfail flags",
            )
            if status == "vmfail_valid":
                number(row, "vm_instruction_error", 32)
        if status in {"entry_failure", "unexpected_exit"}:
            require(meta["case"] in ENTRY, "exit without an entry attempt")
            number(row, "exit_reason", 32)
        if status == "entry_failure":
            require(
                number(row, "exit_reason", 32) & (1 << 31), "missing entry-failure bit"
            )
        if status == "unexpected_exit":
            require(not row["exit_reason"] & (1 << 31), "misclassified entry failure")
        if status == "migration":
            require(
                number(row, "cpu_before") != number(row, "cpu_after"),
                "missing migration",
            )
        return previous
    require(
        number(row, "cpu_before") == number(row, "cpu_after") == meta["cpu"],
        "CPU mismatch",
    )
    common = {"sample", "cpu_before", "cpu_after", "status", "evidence"}
    if meta["case"] in ENTRY:
        allowed = common | {"timestamps", "guest_token", "exit_reason", "guest_rip"}
        if meta["trigger"] == "ept_read":
            allowed.update(("qualification", "gpa", "gla"))
        else:
            allowed.add("exit_length")
            if meta["trigger"] == "cr3_load":
                allowed.add("qualification")
        require(row.keys() <= allowed, "unknown or mixed transition data")
        start, end = check_path(meta, row, data)
    else:
        require(
            row.keys()
            <= common | {"operation", "baseline", "rflags", "expected", "observed"},
            "unknown or mixed instruction data",
        )
        start, end = check_pair(meta, row, data)
    require(start > previous, "reused or reversed sample timestamps")
    return end


def summarize(path):
    data = defaultdict(list)
    counts = Counter()
    digest = hashlib.sha256()
    meta = None
    previous = -1
    with Path(path).open("rb") as stream:
        for line, raw in enumerate(stream, 1):
            digest.update(raw)
            try:
                record = json.loads(
                    raw.decode("utf-8"),
                    object_pairs_hook=unique_object,
                    parse_constant=invalid_constant,
                )
                require(isinstance(record, dict), "expected a JSON object")
                if line == 1:
                    check_metadata(record)
                    meta = record
                else:
                    require(line - 2 < meta["attempts"], "too many attempts")
                    previous = check_attempt(
                        meta, record, line - 2, counts, data, previous
                    )
            except ValueError as error:
                raise ValueError(f"line {line}: {error}") from error
    require(meta is not None, "empty input")
    require(sum(counts.values()) == meta["attempts"], "incomplete run")
    if not counts["ok"]:
        stats = None
    elif meta["case"] in ENTRY:
        stats = {key: distribution(values) for key, values in data.items()}
    else:
        stats = paired(data["operation"], data["baseline"])
        stats["by_order"] = {
            key: distribution(data[key])
            for key in ("baseline_first", "operation_first")
            if data[key]
        }
    return {
        "calibration_status": "uncalibrated",
        "raw_sha256": digest.hexdigest(),
        "metadata": meta,
        "counts": dict(counts),
        "successful_samples": counts["ok"],
        "tsc_ticks": stats,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        result = summarize(args.run)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    if not result["successful_samples"]:
        parser.exit(1, "no successful samples\n")


if __name__ == "__main__":
    main()
