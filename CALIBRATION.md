# VT-x calibration suite

Start with the [audit](AUDIT.md) and [qualification plan](QUALIFICATION.md).
The legacy RDMSR benchmark characterizes its own timestamp and MSR overhead.
Keep this diagnostic separate from VMX measurements.

## Layout

`benchmarks/<operation>/README.md` describes a planned measurement.
Guest VMCALL is the exit trigger within a launch or resume trial.
`benchmarks/cases.tsv` is the inventory. All new hardware collectors are
marked planned. Use [the JSONL format](benchmarks/FORMAT.md) and
`summarize_vmx.py` for future collectors. VMX hardware data is still missing.
The disk-free gem5 regression results in the audit describe simulated behavior.

## Measurement contract

- Run hardware collectors on bare-metal Linux with known VMX ownership. Do
  not run a custom VMX-root collector alongside KVM. Do not automatically
  unload KVM, change boot/security options, or invoke administrative tuning.
- Record CPU model, stepping, microcode, logical CPU and core type, sibling
  state, kernel, TSC frequency, benchmark Git commit, VMX capability MSRs,
  exact command and success check. Record warm/cold setup and retry counts.
  On the 12900K verify the P-core type on the selected logical CPU.
- Preserve raw measurements in invariant TSC ticks. Keep core cycles
  separate. Compare medians, spread and repeatability.
- For root instructions use a matched empty bracket, confirm success and validate
  outputs. Keep one-time setup and teardown out of the timed sample.
- For transitions first report verified round trips or clearly defined cross-mode
  timestamp paths. Do not report independent entry/exit constants from a
  KVM ioctl or from subtracting one guessed value.
- Keep interrupt delivery, EPT violation handling, and post-invalidation
  refill as separate scenarios.

## Four-column CSV diagnostic

Use exactly `sample,operation_ticks,baseline_ticks,status`. Each row
contains one successful pair with status `ok`. Retain all rejected records
separately. To check a success-only extract, run

    python3 summarize_pairs.py path/to/pairs.csv

Use this only when the baseline brackets really match the operation brackets.
The diagnostic checks duplicate sample IDs and reports signed differences.
It accepts a subset of successful attempts, so it cannot prove completeness.
Use the full run format for failed attempts, execution order, VMX flags,
postchecks, CPU IDs and transition markers. Keep synthetic data separate.

## Separate integration milestone

Stock QEMU using KVM inside simulated Linux checks compatibility. Keep it
outside the instruction timers. Start with the pinned Linux 5.4.49 host, require actual
KVM acceleration and a disk-backed guest userspace marker. A modern LTS is
a later compatibility target. Keep integration logs separate from i9 timing.
