"""Exercise the old and new CSV paths with synthetic observations only."""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import calibrate
import host
import summarize
import summarize_pairs
from timing import distribution


ROOT = Path(__file__).resolve().parents[1]
LEGACY = "# cpu=3 msr=0xe8 samples=3 units=tsc_ticks"
CLOCK = (
    " warmup=1000 order=empty_first_even signature=0x90672 core_type=0x40"
    " kernel_tsc_khz=2400000 tsc_den=2 tsc_num=125 crystal_hz=38400000"
)
RDMSR = "\nsample,empty_ticks,rdmsr_ticks\n0,40,50\n1,80,90\n2,40,200\n"
PAIRS = "sample,operation_ticks,baseline_ticks,status\n"
FEEDBACK = " aperf_start=10 mperf_start=12 aperf_end=310 mperf_end=212"


class TimingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "synthetic.csv"

    def write(self, text):
        self.path.write_text(text, encoding="utf-8")
        return self.path

    def test_legacy_and_current_metadata(self):
        for header in [LEGACY, LEGACY + CLOCK]:
            with self.subTest(header=header):
                path = self.write(header + RDMSR)
                self.assertEqual(calibrate.calibration(path), (3, 0xE8, 3, 40, 50))
                stats = summarize.summarize(path)
                self.assertEqual(stats["difference_of_medians"], 50)
                self.assertEqual(stats["paired_difference"]["median"], 10)
                order = stats["paired_difference_by_order"]
                self.assertEqual(order["empty_first"]["median"], 85)
                self.assertEqual(order["rdmsr_first"]["median"], 10)

    def test_header_rejects_nonpositive_estimate_but_preserves_measurements(self):
        path = self.write(
            LEGACY.replace("samples=3", "samples=1")
            + RDMSR.split("0,")[0]
            + "0,50,45\n"
        )
        self.assertEqual(summarize.summarize(path)["paired_difference"]["median"], -5)
        with self.assertRaises(ValueError):
            calibrate.calibration(path)

    def test_clock_diagnostics(self):
        header = LEGACY + CLOCK + FEEDBACK
        clock = summarize.summarize(self.write(header + RDMSR))["clock"]
        self.assertEqual(clock["cpuid_tsc_hz"], 2400000000)
        self.assertEqual(clock["kernel_tsc_hz"], 2400000000)
        self.assertEqual(clock["batch_aperf_mperf_ratio"], 1.5)
        for bad in [
            header.replace("end=212", "end=12"),
            header.replace("end=310", "end=5"),
            LEGACY,
        ]:
            clock = summarize.summarize(self.write(bad + RDMSR))["clock"]
            self.assertIsNone(clock["batch_aperf_mperf_ratio"])
        clock = summarize.summarize(
            self.write(header.replace("den=2", "den=0") + RDMSR)
        )["clock"]
        self.assertIsNone(clock["cpuid_tsc_hz"])

    def test_rdmsr_readers_agree_on_bad_input(self):
        for invalid in [
            RDMSR,
            LEGACY + RDMSR[:-5],
            LEGACY + " cpu=7" + RDMSR,
            LEGACY + " warmup=1" + RDMSR,
            LEGACY + CLOCK + " aperf_start=15" + RDMSR,
            LEGACY + CLOCK + FEEDBACK.replace("start=10", "start=-3") + RDMSR,
            LEGACY + CLOCK.replace("0x40", "oops") + RDMSR,
            LEGACY + CLOCK.replace("empty_first_even", "unknown") + RDMSR,
            LEGACY.replace("0xe8", "0x1") + RDMSR,
            LEGACY.replace("tsc_ticks", "cycles") + RDMSR,
            LEGACY.replace("cpu=3", "cpu=-1") + RDMSR,
            LEGACY.replace("samples=3", "samples=2") + RDMSR,
            LEGACY + RDMSR.replace("1,80", "3,80"),
            LEGACY + RDMSR.replace("1,80", "1,-80"),
            LEGACY + RDMSR.replace("1,80", "1,1,80"),
            LEGACY + RDMSR.replace("1,80", "1"),
            LEGACY + RDMSR.replace("1,80", "1," + str(1 << 64)),
        ]:
            with self.subTest(text=invalid):
                for reader in [summarize.summarize, calibrate.calibration]:
                    with self.assertRaises((ValueError, csv.Error)):
                        reader(self.write(invalid))

    def test_expected_run(self):
        path = self.write(LEGACY + RDMSR)
        cmd = [
            sys.executable,
            str(ROOT / "summarize.py"),
            str(path),
            "--json",
            "--expect",
        ]
        result = subprocess.run(
            cmd + ["3", "3", "0xe8"], capture_output=True, check=True
        )
        self.assertEqual(json.loads(result.stdout)["msr"], "0xe8")
        for args in [["3", "3", "0xe7"], ["1", "3", "0xe8"], ["3", "4", "0xe8"]]:
            result = subprocess.run(cmd + args, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"differs", result.stderr)

    def test_nearest_rank(self):
        self.assertEqual(distribution([2, 10])["p95"], 10)
        self.assertEqual(distribution(range(1, 101))["p95"], 95)
        self.assertEqual(distribution([3])["p99"], 3)
        self.assertEqual(distribution([-2, 1])["median"], -0.5)

    def test_paired_negatives_and_zero(self):
        stats = summarize_pairs.summarize(
            self.write(PAIRS + "0,3,5,ok\n1,2,2,ok\n2,7,4,ok\n")
        )
        self.assertEqual(stats["negative_differences"], 1)
        self.assertEqual(stats["zero_differences"], 1)
        self.assertEqual(stats["paired_difference_median"], 0)
        self.assertEqual(stats["paired_difference_min"], -2)
        self.assertEqual(stats["paired_difference_max"], 3)
        self.assertEqual(stats["calibration_status"], "uncalibrated")

    def test_malformed_or_unsuccessful_pair(self):
        for invalid in [
            "",
            PAIRS,
            PAIRS + "0,3,5,ok\n0,2,2,ok",
            PAIRS + "0,1,1,failure",
            PAIRS + "0,1,1,ok,extra",
            PAIRS + "0,1,1",
            PAIRS + "-1,1,1,ok",
            PAIRS + '0,3,1,"ok',
            PAIRS + "1,3.5,1,ok",
            PAIRS + "1,3,-1,ok",
            PAIRS.strip() + ",status\n0,1,1,vmfail,ok",
            PAIRS.strip() + ",case\n0,1,1,ok,vmread\n1,3,4,ok,vmwrite",
        ]:
            with self.subTest(text=invalid), self.assertRaises((ValueError, csv.Error)):
                summarize_pairs.summarize(self.write(invalid))


class HostTests(unittest.TestCase):
    def test_target_selection(self):
        text = "processor : 0\nmodel : 12\n\nprocessor : 2\nmodel : 13\n"
        self.assertEqual(host.cpu_info(2, text)["model"], "13")
        with self.assertRaises(ValueError):
            host.cpu_info(1, text)
        self.assertTrue(host.contains_cpu("0,2-5,11", 3))
        self.assertFalse(host.contains_cpu("0,2-5,11", 1))
        self.assertFalse(host.contains_cpu("", 0))
        self.assertIsNone(host.contains_cpu(None, 0))

    def test_wrong_host(self):
        state = dict(
            kernel="Linux",
            cpu=3,
            online=True,
            identity={
                "vendor_id": "GenuineIntel",
                "flags": "constant_tsc nonstop_tsc tsc msr",
            },
        )
        host.check_host(state)
        with self.assertRaises(ValueError):
            host.check_host(state, vmx=True)
        state["identity"]["flags"] += " vmx"
        host.check_host(state, vmx=True)
        for bad in [
            dict(kernel="Microsoft-WSL2"),
            dict(online=False),
            dict(identity={**state["identity"], "flags": "hypervisor vmx"}),
        ]:
            with self.assertRaises(ValueError):
                host.check_host({**state, **bad})

    def test_usage_errors_before_external_actions(self):
        for cmd in [
            ["prep.sh", "--cpu"],
            ["prep.sh", "--cpu", "-1"],
            ["prep.sh", "--check", "--no-smt"],
            ["run.sh", "0", "1000001"],
            ["run.sh", "0", "2", "0x09"],
        ]:
            with self.subTest(cmd=cmd):
                result = subprocess.run(
                    ["bash", *cmd], cwd=ROOT, capture_output=True, timeout=3
                )
                self.assertEqual(result.returncode, 2)
