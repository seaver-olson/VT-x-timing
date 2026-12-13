# Can this suite calibrate VMX latency?

**No hardware VMX latency is available yet.** The only working hardware
collector is an ordered RDMSR microbenchmark. All 12 entries in
[the inventory](benchmarks/cases.tsv) are plans. There is no raw hardware
timing file in this checkout. Leave all gem5 latencies uncalibrated.

This audit uses the i9-12900K P-core target in [QUALIFICATION.md](QUALIFICATION.md)
and the neighboring `gem5i9-vmx` checkout at
`16360cb951147c84cf6ab2a4fdd8911b1fbeb446`, branch `i9-calibration`.
Simulator paths below are relative to that checkout. Recheck the mapping
on other branches, especially the in-progress KVM worktree. The older
Skylake logs describe another machine.

The audit host was WSL2. No modules were loaded, no host settings were
changed, and no native VMX timing run took place. The six simulator runs
are archived locally in `results/simulator/16360cb951/`. That ignored
directory includes `summary.csv`, per-run logs, configurations, statistics
and compressed traces. From that directory use `sha256sum -c SHA256SUMS`.
The separate `input-sha256` file uses paths relative to the gem5 checkout.

## Findings in the original folder

Line numbers in this table refer to the initial `per-instruction-calibration`
checkout at `25f817f0f1aca36a7a64a578b4be577ca8aa1089` plus the local
design files. The design files, inventory and paired reader were untracked
at inspection. Include them when moving this work to a physical host.

| Priority | Finding and consequence | Resolution or remaining work |
|---|---|---|
| Blocker | `vmx_main.c:5`, `vmx_entry_exit.c:5`, `vmx_other.c:5` just print the generated RDMSR estimate. `rdmsr_bench.c:40–41` discards the MSR value. Timing a read of APERF measures neither active cycles nor VMX. | The module now records separate batch APERF/MPERF snapshots for frequency diagnostics. Keep `make calibrate` for legacy compatibility. Implement the first hardware pilot below before fitting anything. |
| Blocker | `benchmarks/cases.tsv:9–11` lists launch, resume and VMCALL. Treating these as three independent timings double counts the shared exit. A failed entry can also reach the host return point. | Use the [transition records](benchmarks/FORMAT.md) and the outcome checks below. Keep an uninstrumented guest payload control. |
| High | `summarize_pairs.py:13–31` accepted extra cells, mixed case columns and even a second `status` that could overwrite `vmfail` with `ok`. The four columns cannot prove run completeness or success. | Strict four-column diagnostic. Use the new per-attempt JSONL format for collector development. An offline checker can only check recorded evidence. |
| High | `summarize.py:9–20` discarded metadata and printed TSC ticks for wrong units and truncated input. `calibrate.py:14` silently overwrote duplicate keys. The old p95 index selected the smaller of two samples. | Both readers now share validation. Summaries give nearest-rank tails, per-pair differences and order effects. The legacy header still uses the difference of medians. |
| High | `run.sh:7–12` had no provenance link. `prep.sh:43–57,105–131,149–158` checked system-wide flags, the existence of any isolated CPU and the first CPU's identity. Lack of an lsmod entry was reported as exclusive VMX ownership. | The runner saves per-CPU snapshots, requested settings, source and binary hashes. The module records the target's CPUID and clock fields and rejects unsupported counters. Ownership remains a separate hardware prerequisite. |
| High | `prep.sh:21,79–114` could loop on a missing CPU argument, relax perf permissions and drop caches on every invocation. It did not recheck CPU availability after SMT changes. The second log shows 800000 kHz with zero warnings. | Use `bash prep.sh --check --cpu N` for a read-only snapshot. Removed the unconditional perf, watchdog and cache changes. The explicit administrative tuning mode still changes system state. A frequency snapshot cannot validate a timing interval. |
| Medium | `rdmsr_bench.c:50,84,96` failed compilation on the local 5.4.49 headers and requested up to 16,000,000 contiguous bytes. Older Kbuild ignores `MO=`. | Switched to shared kernel APIs, virtual allocation fallback and an isolated `M=` directory. Verified two builds and their timed instructions. |

## What to measure first

1. **Warm current VMCS, register VMREAD and VMWRITE.** Start with a legal
   natural-width field shared with gem5, e.g. GUEST_RIP (0x681e). Seed a
   known value, alternate distinct writes, capture CF/ZF without intervening
   flag changes and verify values outside the interval. Match register setup,
   clobbers, fences and timestamps in the empty bracket. Inspect disassembly.
   Measure single operations first. Separately test different fields,
   unchanged writes, memory forms, dependent sequences and independent
   batches. A batch slope can describe throughput and a single bracket can
   include serialization. Do not merge those estimates.
2. **Successful launch and resume with one identical guest.** Start with a
   64-bit host and IA-32e guest, a fixed payload ending in VMCALL, no injection,
   no MSR lists, EPT and VPID off. Re-establish clear/current or launched/current
   state and reset the guest entry RIP outside every sample. Verify a fresh
   guest token, raw exit reason 18, saved RIP at the VMCALL and length 3.
   Compare host-only brackets with separately instrumented four-marker runs.
   Report the whole distribution for each. Hold out a second payload and
   CPUID exit. Use separate tests for CR3 loads, interrupts and EPT faults.
3. **Controls and side effects.** Record VMfailInvalid, VMfailValid plus the
   instruction error, exceptions, late entry failures, wrong exits and
   migrations separately. Isolate VMCS switch and reload, active and inactive
   clear, and warm and cold memory. Vary one of entry MSR load, exit MSR store
   and exit MSR load at a time. Preserve the list contents, sizes, alignment,
   locality and effective controls. Measure post-transition refill separately.
4. **Repeatability.** Predeclare the role of each session, exclusion rules,
   acceptable error and held-out configurations. Alternate or randomize pair
   order. Keep signed differences, tail percentiles and rejected attempts.
   Estimate uncertainty from independent session medians. Repetition inside
   one insertion does not give independent sessions. A result sensitive to
   marker placement, clock, order or baseline choice needs a bound or a
   narrower scope.

## Where gem5 currently charges time

| Observation | Source and existing work | Calibration consequence |
|---|---|---|
| VMLAUNCH, VMRESUME | `src/arch/x86/isa/formats/vmx.isa:81–99,293–300` selects `VmxLaunchOp` and `VmxResumeOp` and marks control, serialization and squash. `src/arch/x86/X86CPU.py:73–87` installs the units. `src/cpu/o3/FuncUnitConfig.py:152–173` defaults to 1 cycle, non-pipelined. `src/cpu/o3/inst_queue.cc:993–1043` schedules the attempt before `src/arch/x86/insts/vmx.cc:1419–1550` determines its outcome. | Two O3 issue-to-execute controls. Both charge failures too. A success-only transition delay would need a different charging point. |
| VMCALL, VMXOFF | The same format assigns `No_OpClass`. `insts/vmx.cc:2276–2325` releases root state or sends the guest VMCALL through `vmexitInstruction`. | Neither has a dedicated latency knob. A VMCALL path includes redirect, serialization, context change and refetch. |
| VMREAD, VMWRITE | `src/arch/x86/isa/insts/system/vmx.py:48–72`, `isa/microops/regop.isa:1439–1484`, `insts/vmx.cc:2185–2194,2225–2237`. The VMCS field map uses helper logic. Memory destinations store on VMREAD and memory sources load on VMWRITE. | Match register and memory forms independently. The observed `IntAlu`, `MemRead` and `MemWrite` operations already cost time. Never tune a shared ALU to fit VMX. |
| VMXON, VMCLEAR, VMPTRLD, VMPTRST | `isa/insts/system/vmx.py:29–47` reads pointer operands, reads a physical region header on VMXON and VMPTRLD, or stores the pointer on VMPTRST. `insts/vmx.cc:2197–2273` handles the VMCS lifecycle. | Separate operand-line locality from region locality. A total hardware delta added to these paths would charge some memory work twice. |
| Other exits | `isa/formats/cpuid.isa:77–85` and `insts/vmx.cc:1724–1740` use fault delivery for CPUID and CR accesses. `ept_walker.cc:263–276` constructs EPT fault metadata. `insts/vmx.cc:1558–1721` handles state transfer. | Group by trigger and delivery route. Keep EPT violation, EPT misconfiguration, translation, root handler and re-entry costs separate. |
| TLB, MSR and unsupported features | `src/arch/x86/insts/vmx.cc:1151,1305,1313–1345` flushes translations on state loads and transfers MSR lists with functional memory accesses. `src/arch/x86/isa.cc:170–185,225–232` limits advertised controls. | VPID, INVEPT, INVVPID, VMFUNC, HLT exiting and external-interrupt exiting are outside this revision's advertised profile. Use hardware-only studies for those. Revisit semantics before fitting list length or locality. |

Architecture-relative paths in the table start at `src/arch/x86/`. Minor
supports the entry op classes through a shared unit. Atomic and TimingSimple
are useful for functional checks. None of those runs validates O3 `opLat`.

## Evidence from the local simulator

Disk-free full-system x86, one O3 CPU with caches, default TLB, 2 GHz,
`tests/gem5/x86_paging/config.py --guest vmresume --cpu o3 --caches`.
These were sensitivity checks with deliberately chosen overrides. They
do **not** estimate hardware latency. Every run completed 4,878 instructions
in a single statistics interval, with no separate warm-up or ROI reset.
`simFreq` was 10¹² ticks/s and `system.clk_domain.clock` was 500 ticks/cycle.

| Requested resume / launch cycles | Observed issue → execute cycles per attempt | simTicks | system.cpu.numCycles |
|---|---|---:|---:|
| Defaults 1 / 1 | 7 × 1 and 5 × 1 | 9,463,000 | 18,927 |
| 21 / 1 | 7 × 21 and 5 × 1 | 9,535,000 | 19,071 |
| 1 / 41 | 7 × 1 and 5 × 41 | 9,563,000 | 19,127 |

`vmresume.py::check_trace` matches issue sequence numbers to the executing
VMX instruction. Its check is `(execute_tick - issue_tick) / 500`. Raising
resume by 20 changed total cycles by 144 even though the seven local
delays grew by 140. Use matched markers and rerun the model to measure the
response. Dividing a whole-boot difference by successful entries is biased.

| Opcode | Issued | Committed | Entered non-root | Plain guest | Injected event |
|---|---:|---:|---:|---:|---:|
| VMRESUME | 7 | 6 | 4 | 3 | 1 |
| VMLAUNCH | 5 | 4 | 2 | 1 | 1 |

The first two columns use `system.cpu.issuedInstType_0::Vmx{Resume,Launch}`
and `system.cpu.commit.committedInstType_0::Vmx{Resume,Launch}`.
The last three use `entered VMX non-root`, the guest exit RIP and
`vmresume.c:1259–1400`. Both plain and injected paths exited with reason
18. Exit reason alone loses the distinction.

The separate O3 `vmx_operands` run confirmed the memory operations above.
`vmx_transition` produced 11 ordinary exits (5 VMCALL, 1 CPUID, 2 CR accesses,
3 exception/NMI) and one late failure with reason `0x80000021`.
`ept_entry` produced 40 EPT violations, 8 misconfigurations and 17 VMCALLs.
These are regression workloads with different amounts of work. Do not
compare their whole-run times as instruction costs.

### Offline and build checks

`make test` checks malformed data, wrong CPUs, VMfail outcomes, late
failures, wrong exits, clocks and runner cleanup with synthetic inputs.
The RDMSR module built against the local Linux 5.4.49 tree with GCC 13
and Ubuntu 6.17.0-5-generic headers with GCC 15. The latter reported a
compiler package revision difference and skipped BTF without vmlinux.
Both binaries had the same instructions and register choices between
fences except for the single RDMSR. A temporary userspace harness exercised
the export callbacks at 1, 2 and 1,000,000 synthetic pairs. This leaves
live kernel scheduling, MSR access, clock stability and physical VMX
ownership unverified.

### Reproduce the sensitivity check

Use a built simulator and the existing `vmresume.elf` at the revision above.
The local simulator SHA-256 was
`9b002a2f238449392b966c38c0aefc80115071e4e11bbcc9a868f8d6c313e306`
and the guest SHA-256 was
`509e162cc87e0a2ff48349fe6d1a76dfb56590e0041949af5a17907319ce758c`.

```sh
g=$(realpath ../gem5i9-vmx)
suite=$g/tests/gem5/x86_paging
out=$(mktemp -d)
for pair in 1-1 21-1 1-41; do
    d=$out/$pair
    "$g/build/X86/gem5.opt" --outdir="$d" \
        --debug-flags=IQ,IEW,VMX,Exec,ExecFlags,ExecFetchSeq --debug-file=trace.txt \
        "$suite/config.py" --guest vmresume --cpu o3 --caches \
        --vmresume-latency "${pair%-*}" --vmlaunch-latency "${pair#*-}" || exit 1
    PYTHONPATH="$suite" python3 -c '
from pathlib import Path
import sys, vmresume
print(vmresume.check_trace(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])))
' "$d" "${pair%-*}" "${pair#*-}" || exit 1
done
```

Omit both override arguments to test the actual defaults. Preserve
`config.ini`, `stats.txt`, the command, guest binary, log and trace per run.

## How a measurement can constrain a parameter

For fixed payload and exit trigger, an additive approximation has two
observations, `R_launch = L + P + X` and `R_resume = R + P + X`. Even if
payload cost P is known, increasing both entry terms and decreasing X by
the same amount fits equally well. The contrast only constrains L minus R
under matched conditions. Different triggers add contrasts, without an
absolute reference. Four markers give observable path segments, including
their own fences, stores and pipeline effects. Check marker perturbation
against host-only runs. Summing the segments from the same four timestamps
is an identity, so it cannot independently validate a split.

Convert a physical interval to ns with `1e9 * delta_tsc / verified_tsc_hz`.
For a simulated interval use `1e9 * delta_sim_ticks / simFreq`. The
simulator's TSC reads its CPU cycle counter plus offset
(`src/arch/x86/isa.cc:366–367`). Do not apply hardware TSC frequency to that
value. Fit residuals by varying candidate O3 cycle settings, measuring the
same region each time, and checking held-out runs. Preserve pipeline, cache,
TLB, guest work and failure-path costs already present. If the sensitivity
matrix cannot separate the terms, report the aggregate. Keep the default
profile unchanged.

See the [Intel SDM, Vol. 3C, revision 093](https://cdrdv2-public.intel.com/929361/326019-093-sdm-vol-3c.pdf)
for VMCS state, entry failures (§29.8), exit information (§30.2) and
invalidation (§31.4). [Vol. 3D, revision 093](https://cdrdv2-public.intel.com/929362/332831-093-sdm-vol-3d.pdf)
gives the capability bits and basic exit reasons in Appendices A and C.
The [Linux CPUFreq documentation](https://docs.kernel.org/admin-guide/pm/cpufreq.html)
describes the limits of instantaneous frequency readings.
