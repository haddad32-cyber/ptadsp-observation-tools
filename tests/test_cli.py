"""Run observation_qa.py as a subprocess, the way users and scripts call it."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / "observation_qa.py"
EXAMPLES = SCRIPT.parent / "examples"
SERIES_KEYS = {"stream", "metric", "unit", "first_utc", "last_utc", "observed",
               "expected", "missing", "suspect", "coverage_percent"}


def run(*args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, timeout=60)


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def assertReportShape(self, report):
        self.assertEqual(set(report), {"format_version", "cadence_seconds", "rows", "series"})
        self.assertEqual(report["format_version"], 1)
        self.assertIsInstance(report["rows"], int)
        self.assertIsInstance(report["series"], list)
        for group in report["series"]:
            self.assertEqual(set(group), SERIES_KEYS)

    def test_check_examples_exit_zero_with_json_report(self):
        reports = []
        for name in ("light.csv", "light.jsonl"):
            with self.subTest(example=name):
                result = run("check", EXAMPLES / name, "--cadence-seconds", 10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                report = json.loads(result.stdout)
                self.assertReportShape(report)
                self.assertEqual((report["cadence_seconds"], report["rows"]), (10, 9))
                east, west = report["series"]
                self.assertEqual((east["stream"], east["suspect"], east["coverage_percent"]),
                                 ("demo-east", 1, 100))
                self.assertEqual((west["stream"], west["missing"], west["coverage_percent"]),
                                 ("demo-west", 1, 80))
                reports.append(report)
        self.assertEqual(*reports)

    def test_barn_example_reports_gap_and_suspect_reading(self):
        reports = []
        for name in ("barn.csv", "barn.jsonl"):
            with self.subTest(example=name):
                result = run("check", EXAMPLES / name, "--cadence-seconds", 60)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertReportShape(report)
                self.assertEqual(report["rows"], 54)
                found = {(g["stream"], g["metric"]): (g["missing"], g["suspect"], g["coverage_percent"])
                         for g in report["series"]}
                self.assertEqual(found, {
                    ("pen-1", "temperature_c"): (0, 1, 100),
                    ("pen-1", "relative_humidity_pct"): (0, 0, 100),
                    ("pen-2", "temperature_c"): (3, 0, 80),
                    ("pen-2", "relative_humidity_pct"): (3, 0, 80),
                })
                reports.append(report)
        self.assertEqual(*reports)

    def test_barn_example_fails_strict_policy(self):
        result = run("check", EXAMPLES / "barn.csv", "--cadence-seconds", 60,
                     "--policy", "min-coverage=95,max-suspect=0")
        self.assertEqual(result.returncode, 3)
        self.assertEqual(result.stderr.count("policy breach"), 3)
        self.assertIn("pen-2/temperature_c min-coverage", result.stderr)
        self.assertIn("pen-1/temperature_c max-suspect", result.stderr)

    def test_demo_then_check_round_trip(self):
        for suffix in ("csv", "jsonl"):
            with self.subTest(suffix=suffix):
                path = self.root / f"demo.{suffix}"
                result = run("demo", path)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertTrue(path.exists())
                checked = run("check", path, "--cadence-seconds", 10)
                self.assertEqual(checked.returncode, 0, checked.stderr)
                self.assertReportShape(json.loads(checked.stdout))

    def test_demo_refuses_overwrite_and_bad_suffix(self):
        existing = self.root / "demo.csv"
        existing.write_text("existing", encoding="utf-8")
        for path in (existing, self.root / "demo.txt"):
            with self.subTest(path=path.name):
                result = run("demo", path)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertNotEqual(result.stderr.strip(), "")
        self.assertEqual(existing.read_text(encoding="utf-8"), "existing")
        self.assertFalse((self.root / "demo.txt").exists())

    def test_check_validation_and_file_errors_exit_one(self):
        bad = self.root / "bad.jsonl"
        bad.write_text('{"time_utc": "nope"}\n', encoding="utf-8")
        cases = {
            "invalid row": (bad, 10, "line 1"),
            "missing file": (self.root / "absent.csv", 10, ""),
            "zero cadence": (EXAMPLES / "light.csv", 0, "positive integer"),
            "off-grid cadence": (EXAMPLES / "light.csv", 7, "cadence grid"),
        }
        for label, (path, cadence, message) in cases.items():
            with self.subTest(label):
                result = run("check", path, "--cadence-seconds", cadence)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_invalid_syntax_exits_two(self):
        for args in ((), ("check", EXAMPLES / "light.csv"),
                     ("check", EXAMPLES / "light.csv", "--cadence-seconds", "ten"),
                     ("demo",), ("unknown",)):
            with self.subTest(args=args):
                result = run(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("usage:", result.stderr)

    def test_check_skips_blank_jsonl_lines(self):
        lines = (EXAMPLES / "light.jsonl").read_text(encoding="utf-8").splitlines()
        path = self.root / "spaced.jsonl"
        path.write_text("\n" + "\n\n".join(lines[:3]) + "\n  \t\n" + "\n".join(lines[3:]) + "\n\n",
                        encoding="utf-8")
        result = run("check", path, "--cadence-seconds", 10)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = run("check", EXAMPLES / "light.jsonl", "--cadence-seconds", 10)
        self.assertEqual(json.loads(result.stdout), json.loads(expected.stdout))


if __name__ == "__main__":
    unittest.main()
