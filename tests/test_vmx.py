"""Synthetic VMX records test measurement boundaries, never hardware latency."""

import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import summarize_vmx as vmx


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"


def example(name):
    return [
        json.loads(line)
        for line in (FIXTURES / f"{name}.jsonl").read_text().splitlines()
    ]


class VMXTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "run.jsonl"
        self.root, self.pair = example("vmread")[:2]
        self.entry, self.trip = example("vmresume")[:2]
        self.root["attempts"] = self.entry["attempts"] = 1

    def run_records(self, *records):
        self.path.write_text("".join(json.dumps(o) + "\n" for o in records))
        return vmx.summarize(self.path)

    def test_inventory(self):
        with (ROOT / "benchmarks/cases.tsv").open() as source:
            inventory = list(csv.DictReader(source, delimiter="\t"))
        self.assertEqual({r["case"] for r in inventory}, set(vmx.STATES) | {"vmcall"})
        for case in inventory:
            self.assertTrue(
                (ROOT / "benchmarks" / case["case"] / "README.md").is_file()
            )
            self.assertTrue(case["status"])

    def test_pair_and_mixed_outcomes(self):
        path = FIXTURES / "vmread.jsonl"
        stats = vmx.summarize(path)
        self.assertEqual(
            stats["raw_sha256"], hashlib.sha256(path.read_bytes()).hexdigest()
        )
        self.assertEqual(stats["calibration_status"], "uncalibrated")
        self.assertEqual(stats["counts"], {"ok": 3, "vmfail_valid": 1})
        self.assertEqual(stats["tsc_ticks"]["paired_difference"]["median"], 20)
        self.assertEqual(stats["tsc_ticks"]["negative_differences"], 1)
        self.assertEqual(stats["tsc_ticks"]["by_order"]["operation_first"]["median"], 8)

    def test_split_intervals_are_raw(self):
        stats = vmx.summarize(FIXTURES / "vmresume.jsonl")
        self.assertEqual(stats["counts"], {"ok": 1, "entry_failure": 1})
        estimates = {k: v["median"] for k, v in stats["tsc_ticks"].items()}
        self.assertEqual(
            estimates,
            {
                "round_trip": 530,
                "host_to_guest_marker": 200,
                "guest_payload": 30,
                "guest_to_host_marker": 300,
            },
        )

    def test_host_only_trip_with_offset(self):
        meta = dict(
            self.entry,
            case="vmlaunch",
            state="clear",
            markers="host",
            primary=1 << 3,
            tsc_offset=999,
            common_tsc_verified=False,
        )
        result = self.run_records(meta, dict(self.trip, timestamps=[1000, 1500]))
        self.assertEqual(list(result["tsc_ticks"]), ["round_trip"])
        self.assertEqual(result["tsc_ticks"]["round_trip"]["median"], 500)

    def test_other_triggers(self):
        for trigger, reason, length, primary in [
            ("cpuid", 10, 2, 0),
            ("hlt", 12, 1, 128),
        ]:
            meta = dict(self.entry, trigger=trigger, primary=primary)
            record = dict(self.trip, exit_reason=reason, exit_length=length)
            self.assertEqual(self.run_records(meta, record)["successful_samples"], 1)
            with self.assertRaises(ValueError):
                self.run_records(meta, self.trip)

    def test_control_register_exit(self):
        meta = dict(self.entry, trigger="cr3_load", primary=1 << 15, cr3_target_count=0)
        record = dict(self.trip, exit_reason=28, qualification=3)
        self.assertEqual(self.run_records(meta, record)["successful_samples"], 1)
        for wrong in [0x13, 0x103, 0, 4]:
            with self.assertRaises(ValueError):
                self.run_records(meta, dict(record, qualification=wrong))
        with self.assertRaises(ValueError):
            self.run_records(dict(meta, cr3_target_count=1), record)

    def test_ept_read_address_and_final_access(self):
        meta = dict(
            self.entry,
            trigger="ept_read",
            primary=1 << 31,
            secondary=2,
            ept="4K leaf",
            expected_gpa=8192,
            expected_gla=16384,
        )
        record = dict(
            self.trip, exit_reason=48, qualification=0x181, gpa=8192, gla=16384
        )
        del record["exit_length"]
        self.assertEqual(self.run_records(meta, record)["successful_samples"], 1)
        for wrong in [
            dict(qualification=0x81),
            dict(qualification=0x182),
            dict(qualification=0x189),
            dict(gpa=16384),
            dict(gla=8192),
            dict(exit_reason=49),
            dict(exit_length=3),
        ]:
            with self.assertRaises(ValueError):
                self.run_records(meta, {**record, **wrong})

    def test_valid_instruction_variants(self):
        for case in [
            "vmread",
            "vmwrite",
            "vmptrld",
            "vmptrst",
            "vmclear",
            "vmxon",
            "vmxoff",
        ]:
            for state in vmx.STATES[case]:
                meta = dict(self.root, case=case, state=state)
                if case in {"vmread", "vmwrite"}:
                    meta["operand"] = "mem"
                else:
                    del meta["operand"], meta["field"]
                pair = self.pair
                if case == "vmptrst" and state == "no-current":
                    pair = dict(pair, expected=(1 << 64) - 1, observed=(1 << 64) - 1)
                self.assertEqual(self.run_records(meta, pair)["successful_samples"], 1)

    def test_field_and_pointer_evidence(self):
        for encoding in [0x681F, 0x781E, 0x10000]:
            with self.subTest(encoding=encoding), self.assertRaises(ValueError):
                self.run_records(dict(self.root, field=encoding), self.pair)
        for encoding, value in [(0x800, 1 << 16), (0x4000, 1 << 32), (0x2011, 1 << 32)]:
            with self.subTest(encoding=encoding), self.assertRaises(ValueError):
                self.run_records(
                    dict(self.root, field=encoding),
                    dict(self.pair, expected=value, observed=value),
                )
        with self.assertRaises(ValueError):
            self.run_records(
                dict(self.root, case="vmptrst", state="no-current"), self.pair
            )

    def test_invalidations_need_instruction_and_type_bits(self):
        for case, instruction, base, types in [
            ("invept", 20, 24, [1, 2]),
            ("invvpid", 32, 40, [0, 1, 2, 3]),
        ]:
            for kind in types:
                with self.subTest(case=case, kind=kind):
                    caps = (1 << instruction) | (1 << (base + kind))
                    meta = dict(
                        self.root,
                        case=case,
                        state="root",
                        type=kind,
                        descriptor="fixed",
                        ept_vpid_cap=caps,
                    )
                    del meta["operand"], meta["field"]
                    self.assertEqual(
                        self.run_records(meta, self.pair)["successful_samples"], 1
                    )
                    for incorrect in [0, 1 << instruction, 1 << (base + kind)]:
                        with self.assertRaises(ValueError):
                            self.run_records(
                                dict(meta, ept_vpid_cap=incorrect), self.pair
                            )
                    with self.assertRaises(ValueError):
                        self.run_records(dict(meta, type=64), self.pair)

    def test_bad_instruction_or_path(self):
        for changes in [
            dict(rflags=1),
            dict(rflags=64),
            dict(observed=0),
            dict(cpu_before=1),
            dict(cpu_after=3),
            dict(case="vmwrite"),
            dict(operation=[100, 200]),
            dict(operation=[139, 139]),
            dict(operation=[2**64, 2**64 + 1]),
            dict(baseline=[1, False]),
            dict(sample=1),
            dict(status="unknown"),
            dict(timestamps=[100, 150]),
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_records(self.root, {**self.pair, **changes})
        for changes in [
            dict(guest_token=0),
            dict(guest_token=True),
            dict(exit_reason=(1 << 31) | 18),
            dict(exit_reason=10),
            dict(guest_rip=17),
            dict(exit_length=2),
            dict(timestamps=[100, 200, 199, 220]),
            dict(timestamps=[100, 220]),
            dict(baseline=[1, 3]),
            dict(cpu_after=1),
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_records(self.entry, {**self.trip, **changes})

    def test_missing_provenance_or_mismatched_scope(self):
        for changes in [
            dict(case="vmcall"),
            dict(case="vmlaunch"),
            dict(batch_size=2),
            dict(cpu=True),
            dict(invariant_tsc=False),
            dict(tsc_hz=0),
            dict(tsc_hz=2e9),
            dict(microcode=""),
            dict(core_type=32),
            dict(units="cycles"),
            dict(source="KVM_RUN"),
            dict(gem5_revision="HEAD"),
            dict(fixture_sha256="unknown"),
            dict(common_tsc_verified=False),
            dict(primary=1 << 12),
            dict(tsc_offset=1),
            dict(primary=1 << 31, secondary=1 << 25, tsc_multiplier=1 << 48),
            dict(trigger="hlt"),
            dict(secondary=2),
            dict(primary=1 << 31, secondary=2),
            dict(primary=1 << 31, secondary=32, vpid=0),
            dict(exit=0),
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.run_records({**self.entry, **changes}, self.trip)

    def test_bad_files(self):
        for invalid in [
            "",
            "[]",
            "null",
            '{"schema": "first", "schema": "last"}',
            '{"a":NaN}',
            "{",
        ]:
            self.path.write_text(invalid)
            with self.subTest(raw=invalid), self.assertRaises(ValueError):
                vmx.summarize(self.path)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.run_records(self.root)
        with self.assertRaisesRegex(ValueError, "too many"):
            self.run_records(self.root, self.pair, self.pair)
        with self.assertRaisesRegex(ValueError, "reused"):
            self.run_records(
                dict(self.root, attempts=2), self.pair, dict(self.pair, sample=1)
            )

    def test_only_failures_preserved_and_cli_unsuccessful(self):
        bad = [
            dict(status="migration", cpu_before=2, cpu_after=3),
            dict(status="vmfail_invalid", rflags=3),
            dict(status="vmfail_valid", rflags=66, vm_instruction_error=5),
            dict(status="unexpected_exit", exit_reason=12),
            dict(status="entry_failure", exit_reason=(1 << 31) | 33),
            dict(status="fault"),
            dict(status="rejected"),
            dict(status="bad_result"),
        ]
        result = self.run_records(
            dict(self.entry, attempts=len(bad)),
            *[dict(record, sample=i, detail="test") for i, record in enumerate(bad)],
        )
        self.assertIsNone(result["tsc_ticks"])
        self.assertEqual(result["counts"], dict.fromkeys(vmx.FAILURES, 1))
        cmd = [sys.executable, str(ROOT / "summarize_vmx.py"), str(self.path)]
        result = subprocess.run(cmd, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["successful_samples"], 0)
        for status in [
            dict(status="vmfail_valid", rflags=0, vm_instruction_error=7),
            dict(status="entry_failure", exit_reason=33),
            dict(status="unexpected_exit", exit_reason=(1 << 31) | 33),
            dict(status="migration", cpu_before=2, cpu_after=2),
        ]:
            with self.assertRaises(ValueError):
                self.run_records(self.entry, dict(status, sample=0, detail="test"))
