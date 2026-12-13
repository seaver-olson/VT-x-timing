"""Check one success-only CSV of matched TSC brackets. No provenance is inferred."""

import argparse
import csv
import json
from pathlib import Path

from timing import observations, paired, unsigned


def summarize(path):
    seen = set()
    operation, baseline = [], []
    columns = ("sample", "operation_ticks", "baseline_ticks", "status")
    with Path(path).open(newline="", encoding="utf-8") as data:
        for row in observations(data, columns):
            sample = unsigned(row["sample"], "sample")
            if sample in seen:
                raise ValueError(f"duplicate sample {sample}")
            seen.add(sample)
            if row["status"] != "ok":
                raise ValueError(f"sample {sample} did not report success")
            operation.append(unsigned(row["operation_ticks"], "operation_ticks"))
            baseline.append(unsigned(row["baseline_ticks"], "baseline_ticks"))
    stats = paired(operation, baseline)
    return {
        "unit": "TSC ticks",
        "calibration_status": "uncalibrated",
        "samples": len(seen),
        "operation_median": stats["operation"]["median"],
        "baseline_median": stats["baseline"]["median"],
        "paired_difference_median": stats["paired_difference"]["median"],
        "paired_difference_min": stats["paired_difference"]["min"],
        "paired_difference_max": stats["paired_difference"]["max"],
        **stats,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.csv), indent=2))
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
