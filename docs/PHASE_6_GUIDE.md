# Phase 6 Guide: Testing, CI, Docs and Deployment

Phases 1 to 5 built a working platform. Phase 6 makes it **trustworthy and
shareable**:

- tests that run anywhere, without internet, in seconds;
- a robot (GitHub Actions) that runs those tests on every change;
- a measure of how much of the code the tests actually exercise (coverage);
- a public web link to the dashboard (Streamlit Community Cloud);
- two fixes from the preview review.

Read this alongside `data/sample_provider.py`, `tests/test_dashboard_offline.py`,
`tests/test_providers_and_cache.py` and `.github/workflows/tests.yml`.

---

## 1. What was added or changed

| File | Job |
|---|---|
| `data/sample_provider.py` | `SampleDataProvider`: made-up but repeatable prices, no internet |
| `dashboard/data.py` | `data_source()`: picks Yahoo or sample data from `FMI_DATA_SOURCE` |
| `dashboard/ui.py` | Sidebar warning when sample data is on |
| `utils/config.py` | `DATA_SOURCE_ENV_VAR`, `PERIOD_DAYS` |
| `tests/test_dashboard_offline.py` | 19 tests: every page, daily and weekly, every period, error messages |
| `tests/test_sample_provider.py` | 7 tests: the sample data behaves like real data |
| `tests/test_providers_and_cache.py` | 11 tests: Yahoo retries and error types, cache expiry and corruption |
| `.github/workflows/tests.yml` | CI: ruff + offline tests on Python 3.12 and 3.13 |
| `.coveragerc` | Which folders coverage measures |
| `requirements.txt` / `requirements-dev.txt` | Split into "needed to run" and "needed to develop" |
| `pages/risk_returns.py`, `pages/stock_analysis.py`, `pages/compare.py` | Summary tables show every row (no inner scrollbar) |
| `visualization/charts.py` | Volatility chart: dashed average line, label moved off the line |

Tests: **194 → 231** (219 offline, 12 need internet). Coverage of the offline
tests: **96%**.

---

## 2. Why the tests needed a fake data source

Before Phase 6, the dashboard tests downloaded real prices from Yahoo. That has
three problems:

1. **No internet, no tests.** On a train or in an exam lab they simply fail.
2. **Yahoo blocks cloud servers.** GitHub Actions and Streamlit Cloud run on
   shared data-centre IP addresses that Yahoo often rate-limits. A test that
   fails because Yahoo said "too many requests" tells you nothing about *your*
   code. Tests like that are called **flaky**, and people learn to ignore them,
   which is worse than having no test.
3. **Prices change every day,** so you cannot check exact numbers.

The fix uses the design decision from Phase 1: every data source is a
`MarketDataProvider` with one method, `fetch()`. So we wrote a second provider
that invents prices, and nothing else in the app had to change. This is the
**Strategy pattern** paying off.

### How the made-up prices work

```python
rng = np.random.default_rng(zlib.crc32(ticker.encode()))   # seed from the name
walk = np.cumsum(rng.normal(drift, daily_vol, full_days))  # random walk of log returns
close = start_price * np.exp(walk)
```

- Each day's log return is a random number with a small average (`drift`) and
  a spread (`daily_vol`, 1.2% to 2.2% for stocks, 0.9% for the index). This is
  exactly the model behind annualised volatility in Phase 2.
- `zlib.crc32` turns the ticker into a number, used as the random **seed**. Same
  seed, same random numbers, so RELIANCE gets the same history on every run and
  on every computer. (Python's own `hash()` would not work: it changes between
  runs on purpose.)
- It always draws ten years and keeps the tail, so the 6-month history is the
  last part of the 1-year history, like real data.
- High is above both Open and Close, Low below both, weekends are skipped, and
  the output goes through the same `clean_price_data()` as Yahoo data.

**It is never confused with real data:** it is never written to the disk cache,
the caption under each chart says "from sample data", and the sidebar shows a
warning.

### Switching it on

| Where | Command |
|---|---|
| macOS / Linux | `FMI_DATA_SOURCE=sample streamlit run app.py` |
| Windows PowerShell | `$env:FMI_DATA_SOURCE="sample"; streamlit run app.py` |
| Windows cmd | `set FMI_DATA_SOURCE=sample` then `streamlit run app.py` |
| Streamlit Cloud | Secrets box: `FMI_DATA_SOURCE = "sample"` |

Unset it (or close the terminal) to go back to Yahoo.

---

## 3. Testing the dashboard without a browser

`streamlit.testing.v1.AppTest` runs the real `app.py` in memory and lets the
test read what would be on screen:

```python
at = AppTest.from_file("app.py")
at.session_state["interval_label"] = "Weekly"   # same as clicking the sidebar
at.run()
at.switch_page("pages/risk_returns.py")
at.run()
assert not at.exception                          # no crash
assert [m.label for m in at.metric] == ["Total return", "CAGR", ...]
```

Two details worth knowing:

- **Caches leak between tests.** `st.cache_data` lives for the whole Python
  process, and all tests share one process. The `sample_data` fixture clears
  every cache before and after each test, otherwise test 2 could silently reuse
  test 1's data.
- **Parametrize instead of copy-paste.** `@pytest.mark.parametrize` runs one
  test function for each value. Four pages × two intervals = 8 tests from 4 lines.

What these tests check: pages run without errors, show the expected parts, and
show a friendly message for a bad ticker. What they **don't** check: whether the
numbers are right. That is the job of the Phase 2 to 4 tests, which compare
against hand-worked answers. Keep the two kinds separate.

---

## 4. Testing failure paths with a fake yfinance

Coverage showed `data/providers.py` at **40%**: the retry and error code had
never run in a test, because real Yahoo almost always works. Code that never
runs in a test is code you hope works.

`tests/test_providers_and_cache.py` swaps the yfinance module inside the
provider for a tiny stand-in that fails on command:

```python
provider, waits = provider_with([ConnectionError("timeout"),
                                 ConnectionError("timeout"),
                                 ohlcv()], monkeypatch)
provider.fetch("TCS.NS", "1y", "1d")   # fails, fails, then succeeds
assert waits == [1, 2]                 # waited 1s, then 2s: exponential backoff
```

`monkeypatch.setattr("data.providers.time.sleep", waits.append)` replaces
`sleep` with "write down how long you would have slept", so the test is instant
and can still check the waiting pattern. The tests also prove that a 404 is
treated as a bad ticker and **not** retried (retrying a typo three times just
wastes 6 seconds).

Result: `providers.py` 40% → 98%, `cache.py` 72% → 100%.

---

## 5. Coverage: what it tells you and what it doesn't

```bash
pytest -m "not network" --cov
```

prints, for each file, the share of lines that ran during the tests and the
line numbers that never ran. Total: **96%**.

- **Useful for:** finding code no test touches (like the retry loop above).
- **Not proof of correctness:** a line can run in a test whose assertion is
  weak. 100% coverage with bad assertions is still bad testing.
- The CI fails below **90%** (`--cov-fail-under=90`), so coverage can't quietly
  slide as you add features. The remaining 4% is mostly defensive branches
  (e.g. "fewer than 3 bars") that are fine to leave.

---

## 6. Continuous integration (GitHub Actions)

`.github/workflows/tests.yml` tells GitHub: on every push to `main` and every
pull request, start a fresh Ubuntu machine, install Python 3.12 **and** 3.13
(the `matrix`), install `requirements-dev.txt`, run `ruff check .`, then run the
offline tests with coverage.

On GitHub you'll see a ✅ or ❌ next to each commit and on each pull request.
Click it to see the log of the failing step. Why it matters:

- "It works on my machine" stops being an argument: a clean machine agrees.
- Two Python versions catch code that only works on one.
- You (or a reviewer) know a PR is safe to merge before reading it.

The network tests are deliberately left out of CI (section 2). Run them
yourself with `pytest` before a release.

---

## 7. Deploy to Streamlit Community Cloud

Free hosting for Streamlit apps, deployed straight from GitHub. You need to do
this yourself because it signs in with your GitHub account.

1. Merge the Phase 6 pull request so `main` has the latest code.
2. Go to **share.streamlit.io** and **Continue with GitHub**. Allow it to see
   your repositories (including private ones, since this repo is private).
3. Click **Create app** → **Yup, I have an app**.
4. Fill in:
   - Repository: `NiravKorat24/financial-market-intelligence`
   - Branch: `main`
   - Main file path: `app.py`
   - App URL (optional): something like `nse-market-intelligence`
5. **Advanced settings** → Python version **3.13** (or 3.12). This can't be
   changed later without deleting and redeploying the app. Leave Secrets empty.
6. Click **Deploy**. The first build takes a few minutes (it installs
   `requirements.txt`). Then you get a `https://<name>.streamlit.app` link.
7. Because the repo is private, the app starts private too: only you can open
   it. To show it to others, open the app's **Share** button and either invite
   their email or make the app public.

### Why `requirements.txt` was split

Streamlit Cloud installs `requirements.txt`. pytest, coverage and ruff are
only needed while developing, so they moved to `requirements-dev.txt` (which
includes `requirements.txt` via `-r`). Smaller install, faster deploys.

### If the deployed app shows "Could not load ..."

Yahoo sometimes rate-limits Streamlit Cloud's servers (search "yfinance
Streamlit Cloud rate limit" and you'll find many reports). In order:

1. Wait a few minutes and reload. The app retries with backoff and then caches
   results for 15 minutes, so it asks Yahoo far less often than you'd think.
2. **Manage app → Reboot** to get a fresh server.
3. For a demo that must work, open **Manage app → Settings → Secrets** and add
   `FMI_DATA_SOURCE = "sample"`. Streamlit turns top-level secrets into
   environment variables, so the app switches to sample data and shows the
   warning in the sidebar. Delete the line to return to live data.

The app sleeps after a period with no visitors; the first visit after that
takes about a minute to wake it.

### Before making the repository public

You said you want to make the repo public when the project is finished. Check:

- `git grep -iE "api[_-]?key|secret|token|password"` finds nothing real (today
  it only finds the `.gitignore` entry and a comment).
- `.streamlit/secrets.toml` and `.env` are in `.gitignore` and were never
  committed: `git log --all -- .streamlit/secrets.toml .env` prints nothing.
- `git log --format='%an <%ae>' | sort -u` lists the author emails in the
  history. Anyone can see these once the repo is public. The commits written
  here use your GitHub noreply address, but three commits (the pull-request
  merges you did on github.com) carry your personal email. If you'd rather
  hide it, turn on GitHub → Settings → Emails → **Keep my email addresses
  private** so future merges use the noreply address. Old commits keep
  whatever email they were made with.

---

## 8. The preview fixes

1. **"All metrics" table cut off.** `st.dataframe` shows about 10 rows and
   scrolls inside its box. The metrics table has 11. Summary tables now use
   `height="content"` so every row shows. The long price table on Stock analysis
   keeps a fixed height on purpose (hundreds of rows).
2. **Volatility label on top of the line.** The "Whole period 24.9%" label sat
   on the reference line, and the volatility curve crossed it. The line is now
   dashed and the label sits above the plot: "Dashed line: whole period 24.9%".
   General rule: put labels where data can't reach them.

`streamlit>=1.52` is now required because `delta_arrow` (used on the metric
cards since Phase 5) appeared in 1.52.

---

## 9. Run everything

```bash
pip install -r requirements-dev.txt
ruff check .                         # style, same as CI
pytest -m "not network"              # 219 offline tests, ~10 s
pytest -m "not network" --cov        # with the coverage table
pytest                               # all 231, needs internet
streamlit run app.py                 # the dashboard on live data
```

Windows: same commands, after `.venv\Scripts\activate`.

---

## 10. Check your understanding

1. Why does the sample provider seed its random numbers with `zlib.crc32`
   and not Python's `hash()`? What would break if it used `hash()`?
2. A test passes on your laptop but fails on GitHub Actions only on Python
   3.12. List two possible causes.
3. Remove the `st.cache_data.clear()` lines from the fixture in
   `test_dashboard_offline.py`, then unset `FMI_DATA_SOURCE` inside one test.
   Would that test still get sample data? Why is that dangerous?
4. Coverage is 96%. Open the report and pick one uncovered line in
   `dashboard/ui.py`. Write a test that covers it. Did your test check the
   result, or only run the line?
5. Exercise: add a `--sample` option to `scripts/analyze_stock.py` that
   analyses made-up prices instead of Yahoo's. What do you pass to
   `MarketDataService(...)`, and why should `use_cache` be `False`?
6. Deploy the app, then add `FMI_DATA_SOURCE = "sample"` in its Secrets.
   What changes on screen, and what stays the same?
