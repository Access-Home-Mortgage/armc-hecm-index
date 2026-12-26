#!/usr/bin/env python3
"""Write docs/hecm-index.json from the FRED WGS1YR CSV (Federal Reserve H.15, 1-year CMT weekly average).

Output: {"index": 4.58, "week_ending": "2026-11-27", "source": "...", "fetched_at": "2026-12-02T21:30:00Z",
         "prior_index": 4.59, "prior_week_ending": "2026-11-20"}
No key, no NPI. Standard library only. Exit code 1 on any problem, leaving the old file untouched.

Pass --if-needed to do nothing when a valid file was already written today (Eastern time).
"""
import csv
import io
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone, date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SERIES = "WGS1YR"
URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + SERIES + "&cosd={cosd}"
SOURCE = "Federal Reserve H.15, 1-year Treasury constant maturity, weekly average (FRED series WGS1YR)"
OUT = Path(__file__).resolve().parent / "docs" / "hecm-index.json"
MIN_INDEX, MAX_INDEX = 0.01, 19.99
MAX_WEEK_AGE_DAYS = 21  # refuse to publish if FRED itself is this far behind
MAX_PRIOR_GAP_DAYS = 14  # an older "prior" week would make the week-over-week check meaningless
MAX_BYTES = 1_000_000
ATTEMPTS = 3
EASTERN = ZoneInfo("America/New_York")
FRIDAY = 4


def parse_week(text):
    """Strict YYYY-MM-DD that is a Friday, which is how H.15 weekly averages are dated."""
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise ValueError("bad date: %r" % (text,))
    d = date.fromisoformat(text)
    if d.weekday() != FRIDAY:
        raise ValueError("week ending %s is not a Friday" % text)
    return d


def parse_rows(text):
    """Return [(week_ending_iso, index_float)] oldest first.

    Blank and "." values are FRED's way of saying "no value" and are skipped. Anything else that is not a
    plain rate means the file is damaged, so the whole file is refused instead of falling back to an older row.
    """
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or [c.strip() for c in rows[0]] != ["observation_date", SERIES]:
        raise ValueError("unexpected CSV header: %r" % (rows[0] if rows else None))
    found = {}
    for r in rows[1:]:
        if not r:
            continue
        if len(r) != 2:
            raise ValueError("damaged CSV row: %r" % (r,))
        week, value = r[0].strip(), r[1].strip()
        parse_week(week)
        if value in ("", "."):
            continue
        if not re.fullmatch(r"[0-9]{1,2}(\.[0-9]{1,2})?", value):
            raise ValueError("bad value for %s: %r" % (week, value))
        if not (MIN_INDEX <= float(value) <= MAX_INDEX):
            raise ValueError("index out of range for %s: %s" % (week, value))
        if week in found:
            raise ValueError("week %s appears twice" % week)
        found[week] = float(value)
    if not found:
        raise ValueError("no valid observation in CSV")
    return sorted(found.items())


def build_payload(text, now):
    rows = parse_rows(text)
    if len(rows) < 2:
        raise ValueError("no prior week in CSV; cannot check the weekly move")
    (prior_week, prior_index), (week, index) = rows[-2:]
    age = (now.astimezone(EASTERN).date() - parse_week(week)).days
    if age > MAX_WEEK_AGE_DAYS or age < 0:
        raise ValueError("latest week %s is %d days from today; not publishing" % (week, age))
    if (parse_week(week) - parse_week(prior_week)).days > MAX_PRIOR_GAP_DAYS:
        raise ValueError("prior week %s is too far before %s" % (prior_week, week))
    # A large weekly move is still written: the widget hides the rate, and check_feed.py raises an alert.
    # Refusing it here would leave last week's rate on the page after a real move.
    return {
        "index": index,
        "week_ending": week,
        "source": SOURCE,
        "fetched_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prior_index": prior_index,
        "prior_week_ending": prior_week,
    }


def fetch(now, opener=urllib.request.urlopen):
    cosd = (now.date() - timedelta(days=90)).isoformat()
    req = urllib.request.Request(URL.format(cosd=cosd), headers={"User-Agent": "Python-urllib/3.12"})
    with opener(req, timeout=30) as r:
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("response is larger than %d bytes" % MAX_BYTES)
    return body.decode("utf-8")


def read_existing(path):
    """Return the published payload, or None if the file is missing or unreadable."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        parse_week(payload["week_ending"])
        return payload
    except (OSError, ValueError, KeyError, TypeError):
        return None


def refuse_older_week(payload, existing, now):
    today = now.astimezone(EASTERN).date().isoformat()  # a published week in the future is itself bad; replace it
    if existing and payload["week_ending"] < existing["week_ending"] <= today:
        raise ValueError(
            "FRED returned week %s but %s is already published" % (payload["week_ending"], existing["week_ending"]))


def write_atomic(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv=(), now=None, opener=urllib.request.urlopen, sleep=time.sleep, out=None):
    now = now or datetime.now(timezone.utc)
    out = out or OUT
    existing = read_existing(out)
    if "--if-needed" in argv and existing:
        from check_feed import feed_problems, fetched_on
        if not feed_problems(existing, now)[0] and fetched_on(existing) == now.astimezone(EASTERN).date():
            print("already refreshed today; nothing to do")
            return 0
    for attempt in range(ATTEMPTS):  # FRED sometimes drops a request; retry before giving up
        try:
            payload = build_payload(fetch(now, opener), now)
            refuse_older_week(payload, existing, now)
            write_atomic(out, payload)
            print("wrote", out, payload)
            return 0
        except Exception as e:
            print("attempt %d of %d failed: %s" % (attempt + 1, ATTEMPTS, e), file=sys.stderr)
            if attempt + 1 < ATTEMPTS:
                sleep(5 * (attempt + 1))
    print("ERROR: feed not updated; the last good file is unchanged", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
