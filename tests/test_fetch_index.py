#!/usr/bin/env python3
import sys, json, io
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fetch_index as f

CSV = "observation_date,WGS1YR\n2026-11-13,4.56\n2026-11-20,4.59\n2026-11-27,4.58\n"
NOW = datetime(2026, 12, 2, 21, 30, tzinfo=timezone.utc)
bad = 0

def check(name, cond):
    global bad
    print(("PASS " if cond else "FAIL ") + name)
    bad += 0 if cond else 1

def raises(fn):
    try:
        fn()
    except Exception:
        return True
    return False

p = f.build_payload(CSV, NOW)
check("latest row chosen", p["index"] == 4.58 and p["week_ending"] == "2026-11-27")
check("keys: base four plus prior fields", sorted(p) == ["fetched_at", "index", "prior_index", "prior_week_ending", "source", "week_ending"])
check("prior is the week before the latest", f.parse_prior(CSV, p["week_ending"]) == (p["prior_index"], p["prior_week_ending"]) and p["prior_week_ending"] < p["week_ending"])
check("no prior row, no prior keys", sorted(f.build_payload("observation_date,WGS1YR\n2026-11-27,4.58\n", NOW)) == ["fetched_at", "index", "source", "week_ending"])
check("fetched_at format", p["fetched_at"] == "2026-12-02T21:30:00Z")
check("blank and '.' rows skipped", f.parse_latest(CSV + "2026-12-04,.\n2026-12-11,\n") == (4.58, "2026-11-27"))
check("bad header rejected", raises(lambda: f.parse_latest("date,x\n2026-11-27,4.58\n")))
check("empty rejected", raises(lambda: f.parse_latest("observation_date,WGS1YR\n")))
check("html page rejected", raises(lambda: f.parse_latest("<html>blocked</html>")))
check("out of range rejected", raises(lambda: f.parse_latest("observation_date,WGS1YR\n2026-11-27,45.8\n")))
check("zero rejected", raises(lambda: f.parse_latest("observation_date,WGS1YR\n2026-11-27,0\n")))
check("old data refused", raises(lambda: f.build_payload(CSV, datetime(2027, 1, 10, tzinfo=timezone.utc))))
check("future week refused", raises(lambda: f.build_payload(CSV, datetime(2026, 11, 1, tzinfo=timezone.utc))))
class R(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
check("fetch uses opener", f.fetch(NOW, opener=lambda req, timeout: R(CSV.encode())) == CSV)
sample = json.loads((Path(__file__).resolve().parent.parent / "docs" / "hecm-index.json").read_text())
base = {"fetched_at", "index", "source", "week_ending"}
check("committed sample json shape", set(sample) in (base, base | {"prior_index", "prior_week_ending"}))
for text in (Path(f.__file__).read_text(),):
    check("no em dash in script", "\u2014" not in text)
print("PASS: all fetch_index checks" if not bad else "FAILED %d" % bad)
sys.exit(1 if bad else 0)
