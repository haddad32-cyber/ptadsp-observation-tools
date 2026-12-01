import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from observation_qa import POLICY_EXIT, BatchError, demo, main, summarize


class ObservationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_interleaved_demo_has_expected_coverage(self):
        path = self.root / "sample.csv"
        demo(path)
        report = summarize(path, 10)
        self.assertEqual(report["rows"], 9)
        east, west = report["series"]
        self.assertEqual((east["expected"], east["suspect"], east["missing"]), (5, 1, 0))
        self.assertEqual((west["observed"], west["missing"], west["coverage_percent"]), (4, 1, 80))

    def test_csv_jsonl_equivalence(self):
        results = []
        for suffix in ("csv", "jsonl"):
            path = self.root / ("demo." + suffix)
            demo(path)
            results.append(summarize(path, 10))
        self.assertEqual(*results)

    def test_demo_preserves_existing_files(self):
        path = self.root / "demo.csv"
        path.write_text("existing", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            demo(path)
        self.assertEqual(path.read_text(encoding="utf-8"), "existing")

    def test_reject_duplicate_out_of_order_and_offgrid(self):
        path = self.root / "bad.jsonl"
        demo(path)
        first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
        for timestamp in ("2030-04-01T12:00:00Z", "2030-04-01T11:59:50Z", "2030-04-01T12:00:11Z"):
            with self.subTest(timestamp=timestamp):
                rows = [first, dict(first, time_utc=timestamp)]
                path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
                with self.assertRaisesRegex(BatchError, "line 2"):
                    summarize(path, 10)

    def test_reject_invalid_fields_types_units(self):
        path = self.root / "bad.jsonl"
        demo(path)
        first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
        second = dict(first, time_utc="2030-04-01T12:00:10Z")
        for patch in ({"value": True}, {"value": float("inf")}, {"value": "1"}, {"quality": "other"},
                      {"unit": "footcandle"}, {"extra": 1}, {"time_utc": "2030-02-30T00:00:00Z"}):
            with self.subTest(patch=patch):
                rows = [first, dict(second, **patch)]
                path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
                with self.assertRaisesRegex(BatchError, "line 2"):
                    summarize(path, 10)

    def test_reject_duplicate_keys_and_empty_batch(self):
        path = self.root / "bad.jsonl"
        path.write_text('{"value":1,"value":2}', encoding="utf-8")
        with self.assertRaisesRegex(BatchError, "duplicate JSON field"):
            summarize(path, 10)
        path.write_text("", encoding="utf-8")
        with self.assertRaisesRegex(BatchError, "no observations"):
            summarize(path, 10)

    def test_blank_jsonl_lines_are_skipped(self):
        path = self.root / "demo.jsonl"
        demo(path)
        expected = summarize(path, 10)
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n" + "\n\n".join(lines) + "\n \t\n", encoding="utf-8")
        self.assertEqual(summarize(path, 10), expected)

    def test_blank_lines_keep_original_line_numbers(self):
        path = self.root / "bad.jsonl"
        demo(path)
        first = path.read_text(encoding="utf-8").splitlines()[0]
        path.write_text(first + "\n\n\nnot json\n", encoding="utf-8")
        with self.assertRaisesRegex(BatchError, "line 4"):
            summarize(path, 10)
        path.write_text("\n  \n\n", encoding="utf-8")
        with self.assertRaisesRegex(BatchError, "no observations"):
            summarize(path, 10)

    def test_explicit_positive_cadence(self):
        with self.assertRaisesRegex(BatchError, "positive integer"):
            summarize(self.root/"unused.csv", 0)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sample.csv"
        demo(self.path)

    def run_check(self, *policy):
        out, err = io.StringIO(), io.StringIO()
        args = ["check", str(self.path), "--cadence-seconds", "10"]
        for rules in policy:
            args += ["--policy", rules]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(args)
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def test_without_policy_report_is_unchanged(self):
        code, out, _ = self.run_check()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), summarize(self.path, 10))

    def test_passing_policy_returns_zero(self):
        code, out, err = self.run_check("min-coverage=80,max-suspect=1", "max-missing=1")
        self.assertEqual(code, 0)
        policy = json.loads(out)["policy"]
        self.assertTrue(policy["passed"])
        self.assertEqual(policy["rules"], {"min-coverage": 80, "max-suspect": 1, "max-missing": 1})
        self.assertEqual(err, "")

    def test_breaches_return_policy_exit_and_list_each_series(self):
        code, out, err = self.run_check("min-coverage=90,max-suspect=0,max-missing=0")
        self.assertEqual(code, POLICY_EXIT)
        report = json.loads(out)
        self.assertFalse(report["policy"]["passed"])
        found = {(b["stream"], b["rule"], b["actual"]) for b in report["policy"]["breaches"]}
        self.assertEqual(found, {("demo-east", "max-suspect", 1), ("demo-west", "min-coverage", 80.0),
                                 ("demo-west", "max-missing", 1)})
        self.assertEqual(err.count("policy breach"), 3)

    def test_invalid_policy_is_a_usage_error(self):
        for rules in (("bogus=1",), ("min-coverage",), ("max-suspect=1.5",), ("min-coverage=101",),
                      ("max-missing=-1",), ("min-coverage=nan",), ("max-suspect=0,max-suspect=1",),
                      ("max-suspect=0", "max-suspect=1")):
            with self.subTest(rules=rules):
                code, out, err = self.run_check(*rules)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("--policy", err)

    def test_invalid_batch_still_returns_one(self):
        self.path.write_text("", encoding="utf-8")
        code, _, _ = self.run_check("max-suspect=0")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
