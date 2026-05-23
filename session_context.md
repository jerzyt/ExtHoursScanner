# Session Context -- Extended Hours Liquidity Scanner

Last updated: 2026-05-22
Repo location: PineScripts/ExtHoursScanner/   (or a sibling repo -- TBD)
Current version: 1.1.0

---

## Project Goal

Live terminal dashboard scanning S&P 500 + micro futures for liquidity during
extended hours. Primary use case: identify best paper-trading candidates
pre/post market before committing to live trades at the NY open.

---

## Key Design Decisions

### Liquidity score
score = dollar_volume / (spread_pct + SPREAD_FLOOR)
Rewards tight spreads AND meaningful size equally.
SPREAD_FLOOR (0.05) prevents division-by-zero and stops unrealistically
tight quotes from dominating the ranking.

### Batched subscriptions
IBKR rate-limits concurrent market data lines. Default limit is typically
100 for most plans. Scanner subscribes in batches of 50 with a 2s pause
between batches. Adjust IBKR_BATCH_SIZE and IBKR_BATCH_DELAY_SEC in config.py
if you hit pacing violations (error code 162).

### Front-month futures
lastTradeDateOrContractMonth left empty in contract definition.
IBKR resolves this to the front month automatically. No manual roll needed.

### Dashboard refresh vs data freshness
Visual refresh: 1 second (Rich Live updates clock continuously).
Data re-rank: every REFRESH_INTERVAL_SEC (default 60s).
Quote cache updates continuously via IBKR EWrapper callbacks regardless
of the dashboard cadence -- the dashboard always shows the freshest data.

### Demo mode
DemoScanner class is a drop-in replacement for IBKRScanner.
Serves 25 synthetic stock quotes + 3 futures with realistic ranges.
Prices drift +-0.3% per 2-second cycle. Used for UI development and
testing outside market hours.

### Logging
Logs are written to scanner.log via RotatingFileHandler.
Max size: 1 MB with 1 backup (scanner.log.1). Nothing is written to stdout,
so the Rich dashboard is never interrupted. To monitor live: tail -f scanner.log

---

## IBKR Port Reference

| Port | Mode                  |
|------|-----------------------|
| 7497 | TWS paper trading     |
| 7496 | TWS live trading      |
| 4001 | IB Gateway live       |
| 4002 | IB Gateway paper      |

---

## Files

| File               | Description                          |
|--------------------|--------------------------------------|
| main.py            | Entry point; live/demo mode switch   |
| scanner.py         | IBKR API client; quote cache; SP500  |
| dashboard.py       | Rich terminal UI; table builders     |
| config.py          | All tunable constants                |
| requirements.txt   | Python dependencies                  |
| README.md          | GitHub documentation                 |
| CHANGELOG.md       | Version history                      |
| session_context.md | This file                            |

---

## Environment / Installation Notes

- ibapi must be installed from IBKR's official package, not PyPI.
- Requires protobuf >= 5.29.5 to match ibapi's compiled gencode version.
  If the Anaconda base env pins an older version, use a dedicated conda env:
    conda create -n ext_scanner python=3.11
    conda activate ext_scanner
    pip install rich requests pandas ibapi
    pip install "protobuf>=5.29.5"
- ibapi error() callback signature (ibapi >= 10.19):
    def error(self, reqId, errorTime, errorCode, errorString,
              advancedOrderRejectJson="", extraInfo="")
  The extra errorTime and extraInfo args cause a TypeError on older signatures.
- S&P 500 list scraped from Wikipedia via requests with a custom User-Agent.
  pd.read_html(url) alone returns HTTP 403; must pass response text instead.
- Extended hours data requires IBKR "outside RTH" data subscription.
- MCL (Micro Crude) sometimes has very wide spreads outside Globex core hours.
- Volume reported by IBKR tickSize(8) is cumulative for the day including
  regular hours -- there is no native "extended hours only" volume field.
  Consider tracking delta between refresh cycles for a purer ext-hours figure.

---

## Known Limitations

- S&P 500 list scraped from Wikipedia; may lag index changes by a day or two.
- Extended hours data requires IBKR "outside RTH" data subscription.
- MCL (Micro Crude) sometimes has very wide spreads outside Globex core hours.
- Volume reported by IBKR tickSize(8) is cumulative for the day including
  regular hours -- there is no native "extended hours only" volume field.

---

## Pending / Next Iteration Ideas

- Per-cycle volume delta tracking (ext-hours-only volume rather than day total)
- Alert/highlight when a symbol's liquidity score crosses a configurable threshold
- CSV logging of top-N snapshots each refresh cycle for post-session analysis
- Add options flow data (put/call ratio, unusual options activity) as a column
- Configurable watchlist mode alongside the S&P 500 scan
- Keyboard controls: pause, sort by different column, filter by sector
- Persist session snapshots to SQLite for historical liquidity comparison
