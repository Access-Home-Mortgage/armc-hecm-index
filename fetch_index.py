#!/usr/bin/env python3
"""Write docs/hecm-index.json from the FRED WGS1YR CSV (Federal Reserve H.15, 1-year CMT weekly average).

Output: {"index": 4.58, "week_ending": "2026-11-27", "source": "...", "fetched_at": "2026-12-02T21:30:00Z"}
No key, no NPI. Standard library only. Exit code 1 on any problem, leaving the old file untouched.
"""
import csv
import io
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone, date, timedelta
from pathlib import Path

SERIES = "WGS1YR"
URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + SERIES + "&cosd={cosd}"
SOURCE = "Federal Reserve H.15, 1-year Treasury constant maturity, weekly average (FRED series WGS1YR)"
OUT = Path(__file__).resolve().parent / "docs" / "hecm-index.json"
MIN_INDEX, MAX_INDEX = 0.01, 19.99
MAX_WEEK_AGE_DAYS = 21  # refuse to publish if FRED itself is this far behind


def parse_latest(text):
    """Return (index_float, week_ending_iso) for the newest valid row."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or [c.strip() for c in rows[0]] != ["observation_date", SERIES]:
        raise ValueError("unexpected CSV header: %r" % (rows[0] if rows else None))
    best = None
    for r in rows[1:]:
        if len(r) != 2:
            continue
        d, v = r[0].strip(), r[1].strip()
        if v in ("", "."):
            continue
        try:
            date.fromisoformat(d)
            f = float(v)
        except ValueError:
            continue
        if best is None or d > best[1]:
            best = (f, d)
    if best is None:
        raise ValueError("no valid observation in CSV")
    if not (MIN_INDEX <= best[0] <= MAX_INDEX):
        raise ValueError("index out of range: %s" % best[0])
    return best


def parse_prior(text, latest_week):
    """Return (index_float, week_ending_iso) for the newest valid row before latest_week, or None."""
    best = None
    for r in csv.reader(io.StringIO(text)):
        if len(r) != 2 or r[0].strip() >= latest_week:
            continue
        try:
            date.fromisoformat(r[0].strip())
            f = float(r[1].strip())
        except ValueError:
            continue
        if best is None or r[0].strip() > best[1]:
            best = (f, r[0].strip())
    return best


def build_payload(text, now):
    idx, wk = parse_latest(text)
    age = (now.date() - date.fromisoformat(wk)).days
    if age > MAX_WEEK_AGE_DAYS or age < 0:
        raise ValueError("latest week %s is %d days from today; not publishing" % (wk, age))
    payload = {
        "index": idx,
        "week_ending": wk,
        "source": SOURCE,
        "fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    prior = parse_prior(text, wk)
    if prior is not None:  # the page hides the rate if the weekly move is too large
        payload["prior_index"], payload["prior_week_ending"] = prior
    return payload


def fetch(now, opener=urllib.request.urlopen):
    cosd = (now.date() - timedelta(days=90)).isoformat()
    req = urllib.request.Request(URL.format(cosd=cosd), headers={"User-Agent": "Python-urllib/3.12"})
    with opener(req, timeout=30) as r:
        return r.read().decode("utf-8")


def main():
    now = datetime.now(timezone.utc)
    payload, err = None, None
    for attempt in range(3):  # FRED sometimes drops a request; retry before giving up
        try:
            payload = build_payload(fetch(now), now)
            break
        except Exception as e:
            err = e
            time.sleep(5 * (attempt + 1))
    if payload is None:  # keep the last good file; the page hides it when it ages out
        print("ERROR:", err, file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n")
    print("wrote", OUT, payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
