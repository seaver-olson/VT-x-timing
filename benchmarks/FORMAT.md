# VMX raw observation format

Use this format for one fixture, one case and one independent session per
file. The checker does offline consistency checks only. It neither owns VMX
nor imports numbers into gem5. A valid file can still describe a biased
experiment. The only bundled files are **synthetic parser tests**.

```sh
python3 summarize_vmx.py tests/fixtures/vmread.jsonl
python3 summarize_vmx.py tests/fixtures/vmresume.jsonl
```

Start from [the paired example](../tests/fixtures/vmread.jsonl) or
[the transition example](../tests/fixtures/vmresume.jsonl). Use UTF-8
JSON Lines. Write one metadata object, then one object for every attempt,
including retries and rejected attempts. Keep unsigned values in decimal
integers. Never parse 64-bit timestamps through a floating point type.
Metadata keys are constant throughout a file. Preserve the original file.

## Run metadata

| Required keys | Meaning |
|---|---|
| `schema`, `source`, `role`, `session` | `vmx-v1`, `bare-metal` or `synthetic`, `pilot` or `train` or `holdout`, and a unique session ID |
| `command`, `benchmark_revision`, `gem5_revision`, `binary_sha256`, `fixture_sha256` | Exact invocation, full lowercase Git IDs, SHA-256 of the running collector and of the fixture manifest |
| `cpu`, `model`, `cpuid_signature`, `core_type`, `microcode`, `kernel`, `sibling_state` | Logical CPU number, model name, CPUID.01H.EAX, CPUID.1AH.EAX[31:24], microcode string, kernel and sibling activity. Use core type 64 on the 12900K P-core profile. |
| `units`, `invariant_tsc`, `tsc_hz`, `tsc_source` | `tsc_ticks`, true, positive integer Hz and verification method. No automatic conversion to CPU cycles. |
| `case`, `state`, `vmx_basic`, `fixture`, `cache_state`, `bracket` | Case and state below, raw IA32_VMX_BASIC, preparation and locality, exact marker sequence and ordering |
| `warmup`, `attempts`, `batch_size` | Number discarded before recording, total recorded attempts, and 1 for this single-operation format |

Archive the binary, disassembly, exact source diff for a dirty tree, and
the fixture manifest alongside the run. Include raw CPUID and VMX capability
MSRs, selected controls, VMCS layout/field width, memory types, alignment,
tested mapping and page sizes, exact guest bytes, event injection state,
MSR lists, counter checks and evidence of exclusive ownership. Preserve
before/after CPU snapshots, sibling activity, throttling and interrupt
policy. The parser validates the shape of hashes and computes a digest
of the raw input. It cannot verify that a supplied digest describes the
claimed hardware, binary or VMCS. Keep synthetic fixtures away from hardware
evidence and record simulator outputs separately.

## Matched instruction pairs

Record `postcheck` describing the independently verified result. Restore
the precondition before timing each instruction. Also warm or reset the
control path to the specified state. Exclude setup, postchecks and cleanup
from both brackets. Keep the operand, fence and register scaffolding as
similar as possible. Save flags before anything can clobber them. Inspect
the binary for unintentional moves, memory references and branches.

| Case | Allowed state | Additional data and minimum check |
|---|---|---|
| `vmread`, `vmwrite` | `current` | `field` encoding, `operand` of `reg` or `mem`, compare the known value or untimed readback at the field's accessed width. Check support and writability independently. Use separate files for changed and unchanged writes. |
| `vmxon` | `outside` | Check flags and the resulting initial current-pointer state. Keep VMXOFF outside the operation bracket. |
| `vmxoff` | `root` | Clear any active VMCS first. Verify successful teardown and a subsequent fresh root cycle outside the bracket. |
| `vmclear` | `inactive`, `active-other`, `current` | Check the appropriate current pointer and clear launch state. Keep clean, modified and launched targets separate. |
| `vmptrld` | `no-current`, `reload`, `switch` | Verify the selected pointer and a seeded field. Specify the target's prior activity. |
| `vmptrst` | `current`, `no-current` | Pre-touch and poison the output. Compare the pointer or all-ones sentinel. |
| `invept` | `root` | `type` 1 or 2, `descriptor` description and raw `ept_vpid_cap`. Require bit 20 and the corresponding bit 25 or 26. |
| `invvpid` | `root` | `type` 0 through 3, `descriptor` and raw `ept_vpid_cap`. Require bit 32 and the corresponding bit 40 through 43. |

For invalidation preserve exact descriptor bytes, context, population and
a separate architectural translation check in the fixture evidence. Record
first and steady access times in a separate refill test. Extra invalidation
is permitted on hardware. Do not infer guaranteed retention from a type.

Each successful attempt has `sample` starting at 0, `status` of `ok`,
`cpu_before` and `cpu_after` matching the selected CPU, `rflags` with CF and
ZF clear, numeric `expected` and `observed` postcheck values, and two arrays
`operation` and `baseline`, each containing [start TSC, end TSC]. Use
`evidence` for additional details. Brackets must be ordered and disjoint.
Their timestamps identify which ran first. Alternate or randomize that
order and inspect the order-specific summaries. All signed differences
are retained, including negatives.

## Guest transitions

Use `case=vmlaunch` with `state=clear` or `case=vmresume` with
`state=launched`. Both require a current VMCS. Record the effective raw
controls `pin`, `primary`, `secondary`, `entry`, `exit` and the three separate
`entry_load_count`, `exit_store_count`, `exit_load_count` values. This
fixture uses an IA-32e guest and a 64-bit host. Record `paging`, `tsc_offset`,
`trigger` and expected `trigger_rip`. Include `ept`, `vpid` (nonzero), and
`tsc_multiplier` when the corresponding secondary controls are enabled.
Use only capabilities actually reported on the target CPU.

- For `markers=host` record `timestamps=[H0,H1]`. H0 immediately precedes
  entry and H1 is the earliest practical host marker at VM exit, before the
  handler reads VMCS fields. This is the round trip. Omit guest timestamps.
- For `markers=split` record `timestamps=[H0,G0,G1,H1]`. G0 is the first
  practical guest marker. G1 precedes the trigger. This mode requires
  `common_tsc_verified=true`, no RDTSC interception, zero offset and no
  scaling. Record how the common domain was checked. The checker reports
  H1−H0, G0−H0, G1−G0 and H1−G1 separately. The latter three include marker
  overhead and do not identify intrinsic entry or exit constants.

Use the usual `sample`, `status`, `cpu_before`, `cpu_after` and optional
`evidence`. Require a guest-written `guest_token=sample+1` in a freshly
cleared location, `guest_rip` at the intended trigger and the raw 32-bit
`exit_reason`. Reject any high reason flags in these plain fixtures. Check
`exit_length` only for the defined instruction exits. Do not attach a
fabricated empty bracket to a transition.

| Trigger | Reason | Length | Other evidence |
|---|---:|---:|---|
| `vmcall` | 18 | 3 | Plain unprefixed guest VMCALL |
| `cpuid` | 10 | 2 | Fix leaf and subleaf in the payload |
| `cr3_load` | 28 | 3 | MOV from RAX to CR3, primary bit 15, `cr3_target_count=0`, matching raw `qualification` |
| `ept_read` | 48 | omit | Denied final data read, EPT enabled, verify `qualification`, `gpa`, `gla` against `expected_gpa`, `expected_gla` and access type. Exclude page-walk faults. |
| `hlt` | 12 | 1 | HLT exiting required. Hardware reference only for the audited gem5 branch. |

For injected events, interrupts, other exits, failed-path latency, refill
and batch throughput, define separate fixtures and evidence before
extending the checker. Do not force them into the normal-success path.

## Rejections and interpretation

Every failed attempt needs its sequential `sample`, a nonempty `detail`
and a `status`. Keep partial raw values and diagnostics. Use `vmfail_valid`
(ZF and `vm_instruction_error`) or `vmfail_invalid` (CF), each with
`rflags`. A late `entry_failure` requires bit 31 in `exit_reason`.
An `unexpected_exit` has that bit clear. A `migration` needs differing
CPU IDs. Other statuses are `fault`, `bad_result` and `rejected`.

The CLI exits 2 for malformed or inconsistent evidence, 1 with counts if
nothing succeeded, and 0 for a summary with at least one success.
All summaries remain `uncalibrated`. Review rejected fractions and reasons
before using the successful subset. Never overwrite raw data with a summary.

The architectural reference is the September 2026 Intel SDM revision 093,
[Vol. 3C](https://cdrdv2-public.intel.com/929361/326019-093-sdm-vol-3c.pdf)
§§27–31 and 33, and [Vol. 3D](https://cdrdv2-public.intel.com/929362/332831-093-sdm-vol-3d.pdf)
Appendices A and C.
