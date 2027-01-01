#!/usr/bin/env python3
"""Check the published feed the way a visitor's browser gets it, and report anything stale, missing or wrong.

Prints a Markdown report. Exit code 0 when healthy, 1 when someone needs to look.
Usage: check_feed.py [URL or file path]   (default: the URL the widget reads)
"""
import json
import math
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fetch_index

FEED_URL = "https://raw.githubusercontent.com/Access-Home-Mortgage/armc-hecm-index/main/docs/hecm-index.json"

# These three match CONFIG in widget/hecm-calculator.html. A test fails if they drift apart.
WIDGET_INDEX_MIN, WIDGET_INDEX_MAX = 0.5, 10
WIDGET_MAX_WEEKLY_MOVE = 0.5
WIDGET_WEEK_STALE_DAYS = 14

# A week normally reaches 10 days old before the next one is published (11 with a Monday holiday).
# Alerting after that leaves about three days to fix the feed before the widget hides the rate.
MAX_NORMAL_WEEK_AGE_DAYS = 11
MAX_MISSED_RUNS = 1


def fetched_on(payload):
    """Eastern date of fetched_at."""
    text = payload["fetched_at"]
    if not isinstance(text, str) or not re.fullmatch(r"[0-9-]{10}T[0-9:]{8}Z", text):
        raise ValueError("bad fetched_at: %r" % (text,))
    ts = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return ts.astimezone(fetch_index.EASTERN).date()


def is_rate(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def missed_runs(last, today):
    """Weekdays after the last refresh, up to and including today."""
    return sum((last + timedelta(days=n)).weekday() < 5 for n in range(1, (today - last).days + 1))


def feed_problems(payload, now):
    """Return (problems, warnings). Problems need a person; warnings are only logged."""
    try:
        index, prior = payload["index"], payload["prior_index"]
        week = fetch_index.parse_week(payload["week_ending"])
        prior_week = fetch_index.parse_week(payload["prior_week_ending"])
        fetched = fetched_on(payload)
    except (KeyError, TypeError, ValueError) as e:
        return ["The feed is malformed, so the widget may be hiding the rate: %s: %s" % (type(e).__name__, e)], []
    if not is_rate(index) or not is_rate(prior):
        return ["The feed has a value that is not a number, so the widget is hiding the rate."], []

    problems, warnings = [], []
    today = now.astimezone(fetch_index.EASTERN).date()
    age = (today - week).days
    if age < 0 or fetched > today or fetched < week:
        problems.append("The feed's dates do not make sense: week ending %s, fetched %s, today %s."
                        % (week, fetched, today))
    elif age > WIDGET_WEEK_STALE_DAYS:
        problems.append("The data is stale: week ending %s is %d days old. The widget is hiding the rate."
                        % (week, age))
    elif age > MAX_NORMAL_WEEK_AGE_DAYS:
        problems.append("A new week is overdue: week ending %s is %d days old. The widget hides the rate after %d days."
                        % (week, age, WIDGET_WEEK_STALE_DAYS))
    if not 0 < (week - prior_week).days <= fetch_index.MAX_PRIOR_GAP_DAYS:
        problems.append("The prior week %s does not fit week ending %s." % (prior_week, week))
    if not WIDGET_INDEX_MIN <= index <= WIDGET_INDEX_MAX:
        problems.append("Index %s is outside the widget's %s to %s band, so the widget is hiding the rate."
                        % (index, WIDGET_INDEX_MIN, WIDGET_INDEX_MAX))
    if abs(index - prior) > WIDGET_MAX_WEEKLY_MOVE + 1e-9:
        problems.append("The index moved from %s to %s in a week, more than %s points, so the widget is hiding the rate. "
                        "Compare it with the Federal Reserve H.15 release."
                        % (prior, index, WIDGET_MAX_WEEKLY_MOVE))
    missed = missed_runs(fetched, today)
    if missed > MAX_MISSED_RUNS:
        problems.append("The update job looks stopped: the last refresh was %s and %d weekday runs are missing."
                        % (fetched, missed))
    elif missed:
        warnings.append("No refresh yet for the latest weekday run. The last one was %s." % fetched)
    return problems, warnings


def fred_problems(payload, csv_text):
    """Compare the published values with FRED for the same weeks."""
    rows = dict(fetch_index.parse_rows(csv_text))
    problems = []
    for week_key, index_key in (("week_ending", "index"), ("prior_week_ending", "prior_index")):
        week, published = payload[week_key], payload[index_key]
        if week not in rows:
            problems.append("FRED has no value for the published week %s." % week)
        elif rows[week] != published:
            problems.append("Published %s for week ending %s, but FRED says %s." % (published, week, rows[week]))
    return problems


def read_feed(target, opener=urllib.request.urlopen, sleep=time.sleep):
    if not target.startswith("https://"):
        return json.loads(Path(target).read_text(encoding="utf-8"))
    for attempt in range(3):
        try:
            with opener(urllib.request.Request(target), timeout=30) as r:
                return json.loads(r.read(fetch_index.MAX_BYTES).decode("utf-8"))
        except Exception:
            if attempt == 2:
                raise
            sleep(5 * (attempt + 1))


def main(argv=(), now=None, opener=urllib.request.urlopen, sleep=time.sleep):
    now = now or datetime.now(timezone.utc)
    target = argv[0] if argv else FEED_URL
    payload, warnings = None, []
    try:
        payload = read_feed(target, opener, sleep)
        problems, warnings = feed_problems(payload, now)
    except Exception as e:
        problems = ["The published feed could not be read, so the widget is hiding the rate: %s" % e]
    if not problems:
        try:
            csv_text = fetch_index.fetch(now, opener)
            problems = fred_problems(payload, csv_text)
        except Exception as e:
            warnings.append("Could not compare with FRED this time: %s" % e)

    print("**HECM index feed: %s**\n" % ("needs attention" if problems else "healthy"))
    for p in problems:
        print("- " + p)
    for w in warnings:
        print("- Note: " + w)
    if isinstance(payload, dict):
        print("\nPublished: index %s, week ending %s, fetched %s"
              % tuple(payload.get(k) for k in ("index", "week_ending", "fetched_at")))
    print("\nFeed checked: %s" % target)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
