"""Test RDMSR file handling with a temporary, entirely synthetic runner."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        for file in ("run.sh", "summarize.py", "timing.py", "rdmsr_bench.c"):
            shutil.copy(ROOT / file, self.base)
        (self.base / "build").mkdir()
        (self.base / "build/rdmsr_bench.ko").write_bytes(b"test fixture")
        (self.base / "host.py").write_text('print(\'{"source":"synthetic"}\')\n')
        # Use an isolated PATH. No real privilege or module command is available.
        for program in (
            "dirname",
            "python3",
            "mkdir",
            "mktemp",
            "date",
            "sha256sum",
            "mv",
        ):
            (self.base / program).symlink_to(shutil.which(program))
        (self.base / "git").write_text("#!/bin/sh\nexit 1\n")
        (self.base / "git").chmod(0o700)
        mock = self.base / "sudo"
        mock.write_text("""#!/bin/sh
echo "$1" >> actions
if [ "$1" = "$FAIL" ]; then exit 13; fi
case "$1" in
    insmod|rmmod) exit 0 ;;
    cat)
        echo '# cpu=3 msr=0xe8 samples=2 units=tsc_ticks'
        echo 'sample,empty_ticks,rdmsr_ticks'
        echo '0,40,54'
        echo '1,42,60'
        ;;
    *) exit 99 ;;
esac
""")
        mock.chmod(0o700)

    def invoke(self, fail="", cpu="3"):
        return subprocess.run(
            ["/bin/bash", "run.sh", cpu, "2", "0xe8"],
            cwd=self.base,
            env={"PATH": str(self.base), "FAIL": fail},
            timeout=5,
            text=True,
            capture_output=True,
        )

    def test_files_and_checksums(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("paired_delta count=2", result.stdout)
        self.assertEqual((self.base / "actions").read_text(), "insmod\ncat\nrmmod\n")
        output = self.base / "results"
        self.assertEqual(len(list(output.iterdir())), 5)
        (manifest,) = output.glob("*.sha256")
        subprocess.run(
            ["sha256sum", "-c", manifest],
            cwd=self.base,
            check=True,
            capture_output=True,
        )

    def test_never_unload_after_failed_insert(self):
        self.assertEqual(self.invoke("insmod").returncode, 13)
        self.assertEqual((self.base / "actions").read_text(), "insmod\n")
        self.assertFalse(list((self.base / "results").glob("*.csv")))

    def test_cleanup_on_failed_read(self):
        self.assertEqual(self.invoke("cat").returncode, 13)
        self.assertEqual((self.base / "actions").read_text(), "insmod\ncat\nrmmod\n")

    def test_mismatched_cpu_preserves_evidence(self):
        result = self.invoke(cpu="4")
        self.assertEqual(result.returncode, 2)
        self.assertIn("differs from the request", result.stderr)
        self.assertFalse(list((self.base / "results").glob("*.csv")))
        (raw,) = (self.base / "results").glob("*.csv.partial")
        self.assertIn("0,40,54", raw.read_text())
