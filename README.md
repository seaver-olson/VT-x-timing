# VT-x timing calibration for gem5

**Current status** — the native kernel module measures RDMSR and a matched
empty timestamp bracket. The VMX hardware collectors are planned. No file
here supplies a calibrated VMX latency to gem5.

- [Audit and simulator results](AUDIT.md) identify the two existing O3
  controls and the first measurements to collect.
- [Measurement plan](CALIBRATION.md) and [qualification plan](QUALIFICATION.md)
  describe the i9-12900K P-core study.
- [Case inventory](benchmarks/cases.tsv) and [raw data format](benchmarks/FORMAT.md)
  define the evidence expected from each future collector.

## Offline checks

These commands require Python 3 and no privileges. The included examples
are synthetic. They exercise the parsers and contain no hardware results.

```sh
make test
python3 summarize_vmx.py tests/fixtures/vmread.jsonl
python3 summarize_vmx.py tests/fixtures/vmresume.jsonl
```

For a quick check of an existing four-column CSV of successful pairs use
`python3 summarize_pairs.py pairs.csv`. It cannot check provenance, missing
attempts, timing boundaries or correct VMX operation from that CSV alone.

## Native RDMSR diagnostic

Run on bare-metal Intel x86-64 Linux. Choose an online logical CPU and
verify its core type and sibling activity. CPU 3 below is an example.
Check the machine without changing it first.

```sh
python3 host.py --cpu 3
bash prep.sh --check --cpu 3     # also check for the VMX flag
```

The checks reject WSL and advertised hypervisors. An apparently native
environment, a VMX flag or absence of a KVM module cannot prove exclusive
VMX ownership. RDMSR does not require unloading KVM. The separate
administrative mode of `prep.sh` changes machine-wide policies and has no
rollback. Neither the runner nor the tests call that mode.

Build against the running kernel's headers and explicitly invoke the legacy
runner to collect samples. It uses sudo for module insertion, reading
`/proc/rdmsr_bench` and unloading. Loading an external module taints the
kernel and may be blocked by signing or lockdown policy. This module
does not write MSRs or enter VMX operation.

```sh
make
bash run.sh 3 10000 0xe8        # IA32_APERF
bash run.sh 3 10000 0xe7        # optional IA32_MPERF comparison
bash run.sh 3 10000 0x10        # optional IA32_TIME_STAMP_COUNTER comparison
```

For a different kernel build directory use `make KDIR=/path/to/build`.
Rebuild for each kernel. Outputs go under `build/`. `make clean` removes
that directory. The runner saves the raw CSV, before/after JSON snapshots,
invocation, Git information, hashes and a checksum manifest under `results/`.
Keep these together. Failed runs leave `.csv.partial` for diagnosis. A CSV
gets its final name only after collection, cleanup and validation succeed.
The snapshots surround a wider interval than the timed
loop. Missing sysfs values appear as null. Check the measured CPU and clock
metadata before comparing sessions.

Each insertion probes the allowed MSR with fault handling, discards 1,000
warm-up pairs and records 1 to 1,000,000 pairs. The worker runs on the
selected logical CPU with preemption and maskable interrupts disabled
during each pair. Even sample numbers run the empty bracket first. Odd
numbers run RDMSR first. Both variants include the same timestamp and
register scaffolding.

```text
LFENCE; RDTSC; LFENCE
save start EDX:EAX in registers
load ECX with the MSR index
RDMSR                         # omitted in the empty bracket
LFENCE; RDTSC; LFENCE
```

The timed read value is discarded. Each pair records elapsed TSC ticks
for reading that MSR and for its control. NMI, SMI,
SMT contention, thermal effects and frequency changes can still affect
the distribution. The bracket orders local execution. For store visibility
experiments define a separate fence policy and control, as described in
[Intel SDM Vol. 2B, RDTSC](https://cdrdv2-public.intel.com/929354/253667-093-sdm-vol-2b.pdf#page=567).

```sh
python3 summarize.py results/your-rdmsr-test.csv
python3 summarize.py --json results/your-rdmsr-test.csv
make calibrate CSV=results/your-rdmsr-test.csv
```

Both analysis paths validate the metadata, units, column set, row count,
indices and tick ranges. The reader accepts the original four metadata
fields and the newer extended header. `summarize.py` reports signed paired
differences, order-specific medians, the difference of the two medians,
and nearest-rank tails. `make calibrate` preserves the legacy
`RDMSR_OVERHEAD_TSC_TICKS` definition of median RDMSR minus median empty.
It generates `build/vmx_calibration.h` and builds `vmx_main`,
`vmx_entry_exit` and `vmx_other`. These are print-only stubs. Never subtract
this value from an unrelated VMX bracket.

## Clock interpretation

The new metadata records the kernel's `kernel_tsc_khz` and CPUID leaf 15H.
When the denominator, numerator and crystal frequency are all nonzero,
`tsc_hz = crystal_hz * tsc_num / tsc_den`. Cross-check that value against
the kernel rate multiplied by 1000 and an independent reference. A zero
component means the rate is unavailable from that formula. Keep results in
ticks if the rate is uncertain. See [Intel's CPUID specification, leaf 15H](https://cdrdv2-public.intel.com/774492/325383-sdm-vol-2abcd.pdf)
and [Intel's hybrid core identification guide](https://www.intel.com/content/www/us/en/developer/articles/guide/12th-gen-intel-core-processor-gamedev-guide.html).
On Alder Lake, `core_type=0x40` identifies a P-core and `0x20` an E-core.
Zero is unclassified.

An invariant timestamp counter measures elapsed reference time.
`elapsed_seconds = delta_tsc / tsc_hz`. For APERF and MPERF runs the
module separately reads both counters after warm-up and after the last
pair. The CSV records the four values when those reads succeed.
`batch_aperf_mperf_ratio` is the ratio of the two positive counter deltas.
Missing, stationary or decreasing counters yield no estimate. The TSC-only
run skips both counters. See [Intel SDM Vol. 3B, §17.2](https://cdrdv2-public.intel.com/929360/253669-093-sdm-vol-3b.pdf#page=4).

This ratio covers the whole loop, including scheduling and interrupts
between pairs. Use it as a consistency check across long, active batches.
To estimate active frequency you also need a verified reference rate.
For direct unhalted cycles use properly scheduled Linux perf events.
Never use the batch ratio to claim exact cycles for an individual sample.
