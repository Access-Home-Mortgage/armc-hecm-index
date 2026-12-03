# HECM index auto-update

A weekday GitHub Actions job reads the FRED WGS1YR CSV (the Federal Reserve H.15 1-year CMT weekly average) and writes `docs/hecm-index.json`. GitHub Pages serves that file with `Access-Control-Allow-Origin: *`, and the calculator embed fetches it.

Needed once (Russ's GitHub account, nothing else): create a PUBLIC repo (suggest `armc-hecm-index`), push this folder, Settings > Pages > Deploy from branch `main`, folder `/docs`. The file URL is then `https://<owner>.github.io/armc-hecm-index/hecm-index.json`. Put that URL in `CONFIG.INDEX_URL` in the embed. No secrets, no key. The file holds no personal data.

Run tests: `python3 tests/test_fetch_index.py`. Manual run: Actions tab > update-hecm-index > Run workflow.
