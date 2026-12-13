"""Common readers and statistics for ordered TSC brackets."""

import csv
import re
import statistics
from pathlib import Path


def unsigned(value, name, limit=(1 << 64) - 1):
    """Parse a decimal CSV field without accepting signs, floats or underscores."""
    if not value or not value.isascii() or not value.isdecimal() or int(value) > limit:
        raise ValueError(f"invalid {name}: {value!r}")
    return int(value)


def observations(source, columns):
    """DictReader alone silently drops duplicate headings and pads short rows."""
    reader = csv.reader(source, strict=True)
    header = next(reader, [])
    if len(header) != len(columns) or set(header) != set(columns):
        raise ValueError(f"expected exactly these columns: {','.join(columns)}")
    for row in reader:
        if len(row) != len(columns):
            raise ValueError(f"CSV line {reader.line_num}: wrong number of columns")
        yield dict(zip(header, row))


def distribution(values):
    """Use the conventional median and nearest ranks for tail percentiles."""
    xs = sorted(values)
    if not xs:
        raise ValueError("no samples")

    def rank(p):
        return xs[(len(xs) * p - 1) // 100]

    return {
        "count": len(xs),
        "min": xs[0],
        "p05": rank(5),
        "median": statistics.median(xs),
        "p95": rank(95),
        "p99": rank(99),
        "max": xs[-1],
    }


def paired(operation, baseline):
    if len(operation) != len(baseline):
        raise ValueError("unmatched operation and baseline")
    delta = [a - b for a, b in zip(operation, baseline)]
    return {
        "operation": distribution(operation),
        "baseline": distribution(baseline),
        "paired_difference": distribution(delta),
        "negative_differences": sum(d < 0 for d in delta),
        "zero_differences": delta.count(0),
    }


def read_rdmsr(path):
    with Path(path).open(newline="", encoding="utf-8") as source:
        line = source.readline().strip()
        if not line.startswith("# "):
            raise ValueError("missing rdmsr_bench metadata line")
        fields = {}
        for item in line[2:].split():
            key, sep, value = item.partition("=")
            if not key or not sep or not value or key in fields:
                raise ValueError(f"missing or duplicate metadata: {item}")
            fields[key] = value
        if fields.get("units") != "tsc_ticks":
            raise ValueError("expected units=tsc_ticks")
        cpu = unsigned(fields.get("cpu"), "CPU", (1 << 32) - 1)
        count = unsigned(fields.get("samples"), "sample count", 1_000_000)
        msr_text = fields.get("msr", "")
        if not re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+", msr_text):
            raise ValueError("invalid MSR")
        msr = int(msr_text, 0)
        if msr not in (0xE8, 0xE7, 0x10):
            raise ValueError("invalid MSR")
        # Legacy exports have only four fields. Never silently accept a
        # partial or mislabeled copy of the new header as a legacy run.
        basic = {"cpu", "msr", "units", "samples"}
        if fields.keys() != basic:
            numeric = {"warmup", "kernel_tsc_khz", "tsc_den", "tsc_num", "crystal_hz"}
            extended = basic | numeric | {"signature", "core_type", "order"}
            feedback = {"aperf_start", "mperf_start", "aperf_end", "mperf_end"}
            if fields.keys() == extended | feedback and msr != 0x10:
                for key in feedback:
                    unsigned(fields[key], key)
            elif fields.keys() != extended:
                raise ValueError("incomplete or unknown RDMSR metadata")
            if fields["order"] != "empty_first_even":
                raise ValueError("unexpected pair order")
            for key in numeric:
                unsigned(fields[key], key, (1 << 32) - 1)
            for key, digits in (("signature", 8), ("core_type", 2)):
                if not re.fullmatch(r"0x[0-9a-fA-F]{1,%d}" % digits, fields[key]):
                    raise ValueError(f"invalid {key}")
        empty, measured = [], []
        columns = ("sample", "empty_ticks", "rdmsr_ticks")
        for index, row in enumerate(observations(source, columns)):
            if unsigned(row["sample"], "sample") != index or index >= count:
                raise ValueError(f"expected sequential samples 0 through {count - 1}")
            empty.append(unsigned(row["empty_ticks"], "empty_ticks"))
            measured.append(unsigned(row["rdmsr_ticks"], "rdmsr_ticks"))
        if not empty or len(empty) != count:
            raise ValueError("empty CSV or sample count does not match metadata")
    return cpu, msr, empty, measured, fields
