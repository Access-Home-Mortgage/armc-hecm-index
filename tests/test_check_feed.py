#!/usr/bin/env python3
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import check_feed as c

CSV = "observation_date,WGS1YR\n2026-11-13,4.56\n2026-11-20,4.59\n2026-11-27,4.58\n"
GOOD = {"index": 4.58, "week_ending": "2026-11-27", "source": "s", "fetched_at": "2026-12-02T21:30:00Z",
        "prior_index": 4.59, "prior_week_ending": "2026-11-20"}


def at(day, hour=23, minute=37, month=12):
    return datetime(2026, month, day, hour, minute, tzinfo=timezone.utc)


class Problems(unittest.TestCase):
    def check(self, now=at(2), **changes):
        return c.feed_problems({**GOOD, **changes}, now)

    def assertProblem(self, text, result):
        self.assertIn(text, " ".join(result[0]))

    def test_healthy(self):
        self.assertEqual(self.check(), ([], []))

    def test_normal_calendar_raises_no_alert(self):
        # Day 10 (Monday) and day 11 (Tuesday after a holiday), before the new week arrives.
        self.assertEqual(self.check(at(7), fetched_at="2026-12-07T21:30:00Z"), ([], []))
        self.assertEqual(self.check(at(8), fetched_at="2026-12-08T21:30:00Z"), ([], []))
        # A weekend after a Friday refresh.
        self.assertEqual(self.check(at(6), fetched_at="2026-12-04T22:30:00Z"), ([], []))

    def test_overdue_before_the_widget_hides(self):
        self.assertProblem("overdue", self.check(at(9), fetched_at="2026-12-09T21:30:00Z"))

    def test_stale(self):
        self.assertProblem("stale", self.check(at(12), fetched_at="2026-12-11T21:30:00Z"))

    def test_job_stopped(self):
        problems, warnings = self.check(at(3))
        self.assertEqual((problems, len(warnings)), ([], 1))
        self.assertProblem("looks stopped", self.check(at(4)))

    def test_values_the_widget_hides(self):
        self.assertProblem("band", self.check(index=0.4, prior_index=0.4))
        self.assertProblem("moved", self.check(prior_index=4.07))
        self.assertEqual(self.check(prior_index=4.08)[0], [])

    def test_malformed(self):
        for changes in ({"index": "4.58"}, {"index": None}, {"index": True}, {"index": float("nan")},
                        {"week_ending": "2026-11-26"}, {"week_ending": None}, {"fetched_at": "yesterday"},
                        {"fetched_at": "2026-12-05T21:30:00Z"}, {"prior_week_ending": "2026-11-27"}):
            with self.subTest(changes):
                self.assertTrue(self.check(**changes)[0])
        for payload in ([], None, {}, {k: v for k, v in GOOD.items() if k != "prior_index"}):
            self.assertTrue(c.feed_problems(payload, at(2))[0])

    def test_compared_with_fred(self):
        self.assertEqual(c.fred_problems(GOOD, CSV), [])
        self.assertIn("FRED says 4.58", c.fred_problems({**GOOD, "index": 4.85}, CSV)[0])
        self.assertIn("no value", c.fred_problems({**GOOD, "week_ending": "2026-12-04"}, CSV)[0])


class Main(unittest.TestCase):
    def run_main(self, feed, fred):
        def opener(req, timeout):
            reply = feed if req.full_url == c.FEED_URL else fred
            if isinstance(reply, Exception):
                raise reply
            return io.BytesIO(reply.encode())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = c.main(now=at(2), opener=opener, sleep=lambda s: None)
        return code, out.getvalue()

    def test_healthy(self):
        code, out = self.run_main(json.dumps(GOOD), CSV)
        self.assertEqual(code, 0)
        self.assertIn("healthy", out)

    def test_unreachable_or_damaged_feed(self):
        for feed in (OSError("404"), "{", "[]", "null"):
            code, out = self.run_main(feed, CSV)
            self.assertEqual(code, 1)
            self.assertIn("needs attention", out)

    def test_mismatch_with_fred(self):
        self.assertEqual(self.run_main(json.dumps({**GOOD, "index": 4.6}), CSV)[0], 1)

    def test_fred_outage_alone_is_only_a_note(self):
        code, out = self.run_main(json.dumps(GOOD), OSError("down"))
        self.assertEqual(code, 0)
        self.assertIn("Could not compare", out)


class Agreement(unittest.TestCase):
    """The monitor must judge the feed by the same limits and URL as the widget."""

    def test_widget_config(self):
        html = (ROOT / "widget" / "hecm-calculator.html").read_text()
        for name, value in (("INDEX_MIN", c.WIDGET_INDEX_MIN), ("INDEX_MAX", c.WIDGET_INDEX_MAX),
                            ("MAX_WEEKLY_MOVE", c.WIDGET_MAX_WEEKLY_MOVE), ("WEEK_STALE_DAYS", c.WIDGET_WEEK_STALE_DAYS)):
            self.assertEqual(float(re.search(r"\b%s: ([\d.]+)," % name, html).group(1)), value, name)
        self.assertIn('INDEX_URL: "%s"' % c.FEED_URL, html)

    def test_committed_feed_is_well_formed(self):
        payload = json.loads((ROOT / "docs" / "hecm-index.json").read_text())
        written = datetime.strptime(payload["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertEqual(c.feed_problems(payload, written)[0], [])


class AlertIssue(unittest.TestCase):
    """Runs scripts/alert.sh with a fake gh that records its calls."""

    def alert(self, status, open_issue):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "report").write_text("the report\n")
            (tmp / "gh").write_text(
                '#!/usr/bin/env bash\necho "$1 $2" >> "$LOG"\n'
                'if [ "$2" = list ]; then echo "$ISSUE"; fi\n'
                'while [ $# -gt 0 ]; do if [ "$1" = --body-file ]; then cat "$2" >> "$LOG"; fi; shift; done\n')
            (tmp / "gh").chmod(0o755)
            env = {**os.environ, "PATH": "%s:%s" % (tmp, os.environ["PATH"]), "LOG": str(tmp / "log"),
                   "ISSUE": open_issue, "RUN_URL": "https://example.test/run"}
            subprocess.run([str(ROOT / "scripts" / "alert.sh"), str(status), str(tmp / "report")], env=env, check=True)
            log = (tmp / "log").read_text()
        return [line for line in log.splitlines() if line.startswith("issue ")], log

    def test_calls(self):
        self.assertEqual(self.alert(1, "")[0], ["issue list", "issue create"])
        self.assertEqual(self.alert(1, "7")[0], ["issue list", "issue comment"])
        self.assertEqual(self.alert(0, "7")[0], ["issue list", "issue comment", "issue close"])
        self.assertEqual(self.alert(0, "")[0], ["issue list"])

    def test_body_has_report_and_link(self):
        log = self.alert(1, "")[1]
        self.assertIn("the report", log)
        self.assertIn("https://example.test/run", log)


if __name__ == "__main__":
    unittest.main()
