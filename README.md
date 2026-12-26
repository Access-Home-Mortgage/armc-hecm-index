# HECM index feed and rate widget

| Part | What it does |
| --- | --- |
| `docs/hecm-index.json` | The published feed: the latest 1-year Treasury (CMT) weekly average and the week before it. |
| `fetch_index.py` | Reads FRED series WGS1YR (Federal Reserve H.15) and writes the feed. |
| `check_feed.py` | Checks the published feed and reports anything stale, missing or wrong. |
| `widget/hecm-calculator.html` | The rate and calculator widget that is pasted into the website. |

The widget reads the feed from
`https://raw.githubusercontent.com/Access-Home-Mortgage/armc-hecm-index/main/docs/hecm-index.json`.
GitHub Pages is not used. This repository is public: no secrets, keys or borrower information belong here.

## How it runs

| When | What |
| --- | --- |
| Weekdays, 5:30 PM Eastern | An external job runs `python3 fetch_index.py` and commits the feed as `armc-index-bot`. It is not defined in this repository. |
| Weekdays, 22:50 UTC | `update-hecm-index` does the same, but only if today's update is missing. |
| Every day, 23:37 UTC | `monitor-feed` checks the published feed and compares it with FRED. |
| Every pull request and push to `main` | `ci` runs the tests. |

GitHub can start scheduled workflows late. Both can also be started by hand from the Actions tab.

## What happens when something is wrong

- **FRED is down, or its file is damaged, out of date or out of range:** nothing is written and the last good feed stays. The job exits with code 1.
- **The index moves more than 0.5 points in a week:** the feed is written, but the widget hides the rate and the monitor raises an alert. Keeping the old value would show an outdated rate after a real move.
- **The week is more than 14 days old, or the feed is missing or malformed:** the widget hides the rate and asks visitors to call.

## When an alert opens

The monitor opens one issue, "HECM index feed needs attention", adds a comment each day the problem lasts, and closes the issue when the feed is healthy. To get the emails, choose **Watch > Custom > Issues** on this repository.

1. Read the reason in the issue. An "overdue" alert comes about three days before the widget hides the rate.
2. Run `update-hecm-index` from the Actions tab.
3. If it fails, open the run to see why, and compare with the [H.15 release](https://www.federalreserve.gov/releases/h15/).
4. Do not type a value into the feed by hand.

## Changing the widget

The website does not load the widget from this repository. After a change is merged, paste the whole of `widget/hecm-calculator.html` into the HTML block on both pages that use it: the homepage and `/reverse-mortgage-calculator`.

These values in the widget's `CONFIG` need a person to keep them current:

- `MARGIN` and `MARGIN_SHEET_DATE`: update both together from the lender rate sheet.
- `MCA_BY_YEAR`: add the next year each December, when HUD announces the HECM limit.

`check_feed.py` repeats the widget's limits, and a test fails if the two differ.

## Tests

```bash
python3 -m unittest discover -s tests
npm ci && npx playwright install chromium && npm test
```
