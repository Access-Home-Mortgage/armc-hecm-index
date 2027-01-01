#!/usr/bin/env python3
import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fetch_index as f

HEADER = "observation_date,WGS1YR\n"
CSV = HEADER + "2026-11-13,4.56\n2026-11-20,4.59\n2026-11-27,4.58\n"
NOW = datetime(2026, 12, 2, 21, 30, tzinfo=timezone.utc)


def opener_for(*replies):
    """Fake urlopen that gives each reply in turn. An exception is raised, text is returned."""
    queue = list(replies)

    def opener(req, timeout):
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply.encode())
    opener.left = queue
    return opener


class Payload(unittest.TestCase):
    def test_newest_week_and_prior_week(self):
        self.assertEqual(f.build_payload(CSV, NOW), {
            "index": 4.58, "week_ending": "2026-11-27", "source": f.SOURCE, "fetched_at": "2026-12-02T21:30:00Z",
            "prior_index": 4.59, "prior_week_ending": "2026-11-20"})

    def test_row_order_does_not_matter(self):
        text = HEADER + "2026-11-27,4.58\n2026-11-13,4.56\n2026-11-20,4.59\n"
        self.assertEqual(f.build_payload(text, NOW), f.build_payload(CSV, NOW))

    def test_blank_and_dot_values_are_skipped(self):
        self.assertEqual(f.parse_rows(CSV + "2026-12-04,.\n2026-12-11,\n"), f.parse_rows(CSV))

    def test_large_move_is_written_so_the_widget_can_hide_it(self):
        self.assertEqual(f.build_payload(CSV + "2026-12-04,5.60\n", datetime(2026, 12, 8, tzinfo=timezone.utc))["index"], 5.6)

    def test_refused(self):
        cases = {
            "empty response": "",
            "wrong header": "date,x\n2026-11-27,4.58\n",
            "no rows": HEADER,
            "html page": "<html>blocked</html>",
            "too high": CSV + "2026-12-04,45.8\n",
            "zero": CSV + "2026-12-04,0\n",
            "negative": CSV + "2026-12-04,-1.00\n",
            "nan": CSV + "2026-12-04,nan\n",
            "nan in prior week": HEADER + "2026-11-20,nan\n2026-11-27,4.58\n",
            "infinity": CSV + "2026-12-04,inf\n",
            "text": CSV + "2026-12-04,abc\n",
            "too many decimals": CSV + "2026-12-04,4.581\n",
            "extra column": CSV + "2026-12-04,4,58\n",
            "cut off row": CSV + "2026-12-0",
            "not a Friday": CSV + "2026-12-03,4.58\n",
            "compact date": CSV + "20261204,4.58\n",
            "impossible date": CSV + "2026-11-31,4.58\n",
            "repeated week": CSV + "2026-11-27,4.60\n",
            "no prior week": HEADER + "2026-11-27,4.58\n",
            "prior week too old": HEADER + "2026-10-30,4.58\n2026-11-27,4.58\n",
        }
        for name, text in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                f.build_payload(text, datetime(2026, 12, 5, 1, tzinfo=timezone.utc))

    def test_old_and_future_weeks_refused(self):
        for now in (datetime(2027, 1, 10, tzinfo=timezone.utc), datetime(2026, 11, 22, tzinfo=timezone.utc)):
            with self.assertRaises(ValueError):
                f.build_payload(CSV, now)


class Job(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "docs" / "hecm-index.json"
        self.sleeps = []

    def run_job(self, *replies, argv=(), now=NOW):
        self.opener = opener_for(*replies)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return f.main(argv, now=now, opener=self.opener, sleep=self.sleeps.append, out=self.out)

    def published(self):
        return json.loads(self.out.read_text())

    def test_writes_the_file(self):
        self.assertEqual(self.run_job(CSV), 0)
        self.assertEqual(self.published(), f.build_payload(CSV, NOW))
        self.assertEqual([p.name for p in self.out.parent.iterdir()], ["hecm-index.json"])

    def test_retries_then_succeeds(self):
        self.assertEqual(self.run_job(TimeoutError("slow"), "<html>", CSV), 0)
        self.assertEqual(self.sleeps, [5, 10])

    def test_failure_leaves_the_old_file_untouched(self):
        self.run_job(CSV)
        before = self.out.read_bytes()
        self.assertEqual(self.run_job("", "<html>", OSError("down")), 1)
        self.assertEqual(self.out.read_bytes(), before)

    def test_failure_with_no_old_file_writes_nothing(self):
        self.assertEqual(self.run_job("", "", ""), 1)
        self.assertFalse(self.out.exists())

    def test_never_goes_back_to_an_older_week(self):
        self.run_job(CSV)
        older = HEADER + "2026-11-13,4.56\n2026-11-20,4.59\n"
        self.assertEqual(self.run_job(older, older, older), 1)
        self.assertEqual(self.published()["week_ending"], "2026-11-27")

    def test_replaces_a_damaged_or_future_file(self):
        self.out.parent.mkdir()
        for bad in ("{", "[]", '{"week_ending": "2027-12-31"}'):
            self.out.write_text(bad)
            self.assertEqual(self.run_job(CSV), 0)
            self.assertEqual(self.published()["index"], 4.58)

    def test_oversized_response_refused(self):
        big = "x" * (f.MAX_BYTES + 1)
        self.assertEqual(self.run_job(big, big, big), 1)

    def test_if_needed(self):
        self.run_job(CSV)
        self.assertEqual(self.run_job(argv=["--if-needed"]), 0)
        next_day = datetime(2026, 12, 3, 22, 50, tzinfo=timezone.utc)
        self.assertEqual(self.run_job(CSV, argv=["--if-needed"], now=next_day), 0)
        self.assertEqual(self.published()["fetched_at"], "2026-12-03T22:50:00Z")


class Repository(unittest.TestCase):
    def test_no_em_dash(self):
        skip = {".git", "node_modules", "test-results", "playwright-report", "__pycache__"}
        for path in ROOT.rglob("*"):
            if path.is_file() and not skip & set(path.relative_to(ROOT).parts):
                self.assertNotIn("\u2014".encode(), path.read_bytes(), str(path))


if __name__ == "__main__":
    unittest.main()
