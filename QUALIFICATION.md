# VT-x timing qualification plan: i9-12900K P-core

See [the audit](AUDIT.md) for the tested simulator revision and
[the raw data format](benchmarks/FORMAT.md) for supported pilot records.
The hardware collectors and profile importer remain future work.

**Release rule** — No measurements change gem5 defaults. A named, opt-in
profile may import only parameters whose modeled event and hardware
measurement have matching boundaries. Missing or unidentifiable values stay
uncalibrated; do not substitute zero or a KVM wall-clock result.

## 0. Freeze the contract

- Pin benchmark and simulator revisions, binary hashes, exact command,
  CPU stepping/microcode, kernel, logical CPU and core type, SMT sibling
  state, relevant VMX capability fields, paging/EPT/VPID settings, controls,
  fixture identity, and clock metadata.
- Run on bare-metal Linux, not WSL. Use a dedicated, recoverable setup for
  code that owns VMX root. Abort on competing ownership; no automatic KVM
  unload, module load, boot changes, or CPU tuning from the runner.
- Start with invariant TSC ticks, then nanoseconds using a verified TSC
  frequency. Keep core cycles separate. Match ordered timestamp brackets
  and cross-check effective frequency on longer batches, not by inserting
  APERF reads into every short sample.
- Interleave operation/control trials; preserve raw values and paired
  differences, including negatives; retain migration/failure/rejection
  counts. Report median, tails, and uncertainty across independent sessions.
  Do not equate repeated iterations in one run with independent sessions.
- Before collecting final data, write down acceptance bands and exclusions.
  Base the bands on pilot repeatability and the size of error that could
  change the paper's conclusion. Keep the held-out runs out of the fit.

## 1. Prove the measurement harness: VMREAD and VMWRITE

Start with one pre-touched, current VMCS and a fixed legal field. Validate
instruction success and read-back outside the measured interval; use a
matched control with the same register and timestamp scaffolding.
Inspect the generated instructions to verify what is between timestamps.
Measure register and memory operands separately, and label warm current VMCS
results as such. Vary sample ordering and batch size to check whether the
inferred cost depends on the bracket. If the effect cannot be separated
from bracket uncertainty, publish a bound or no estimate, not a constant.

Then add VMXON, VMXOFF, VMCLEAR, VMPTRLD, and VMPTRST. Record preconditions
and verify the resulting state. Separate current-VMCS reload from switching
VMCS and setup from the timed operation. Don't mix successful instructions
with VMfail or failed entry samples.

## 2. Qualify transitions as paths first

Define marker placement before collecting: root before entry, first
practical guest marker, guest before the chosen exit trigger, and earliest
practical host marker. Start with verified launch/exit and resume/exit
round trips using the same guest payload and exit reason. Require guest
and host markers plus expected exit metadata; a failing launch is not entry.

Cross-mode splits are estimates that include the marker boundaries and
require a verified common TSC domain (no unaccounted offset or scaling).
Show consistency with the measured round trip. If the split is not
identifiable within uncertainty, report only the round-trip distribution.
VMCALL is one exit-trigger path, not a generic VM-exit cost. Vary a single
transition control at a time (for example MSR-list length) in a second
experiment, recording other state and cache conditions. Treat interrupt
delivery separately: distinguish triggering, delivery, and handler work.

KVM ioctl timings and the stock QEMU disk boot are separate integration
checks. Do not subtract an assumed KVM software overhead or fit a raw VM
entry/exit parameter to them.

## 3. Qualify invalidation and translation separately

INVEPT and INVVPID: capability-gate each type and verify the architectural
result; report instruction time separately from subsequent refill.
Record these as hardware reference only until matching gem5 paths exist.

For translation, use the existing i9 pointer-chase/KVM datasets as anchors,
not hidden-walk decomposition. Hold out footprints, mapping arrangements,
and locality regimes. Align page sizes, workload, ROI, core and memory
conditions, and L1 / second-level TLB and walk behavior. Compare observable
counts before latency and explain unmeasurable internals. Do not use VM
transitions inside a translation-only ROI.

## 4. Prove a parameter earns its place in gem5

- Produce a mapping for each proposed parameter: benchmark ID, measurement
  boundaries, units and conversion, exact simulated event or charging
  point, overlap rules, and what is excluded. Check for double charging
  when a cache/TLB/memory path is already timed.
- Close semantic gaps first. The current full transition TLB flush and
  functional MSR-list memory accesses prevent claims that transition
  timing reproduces hardware under varied locality or list length.
- Fit on training cases, then require the frozen profile to reproduce
  held-out cases across independent sessions with the expected directions
  and within prespecified tolerance. Vary parameters across uncertainty
  bounds and check that conclusions still hold. If distinct constants
  fit equally well, keep them uncalibrated or report only the constrained
  aggregate. Keep rejected measurements in the evidence package.
- The importer must fail closed on scope, provenance, unit or semantic
  mismatch. Export accepted, estimated, or uncalibrated status with each
  result; only accepted matches can change the opt-in profile.

## Primary references

- Intel SDM, instruction ordering, time stamp counter and VMX operation:
  https://www.intel.com/content/www/us/en/developer/articles/technical/intel-sdm.html
- Intel Alder Lake P-core PMU events:
  https://perfmon-events.intel.com/platforms/alderlake/core-events/p-core/
- Linux KVM API, KVM_RUN and userspace exits:
  https://docs.kernel.org/virt/kvm/api.html
