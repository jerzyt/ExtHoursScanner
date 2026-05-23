# Extended Hours Liquidity Scanner

A live terminal dashboard that scans S&P 500 stocks and selected micro futures
for liquidity during pre-market (4am-9:30am ET) and post-market (4pm-8pm ET)
sessions. Designed for identifying the best paper-trading candidates before
committing to live trades at the NY open.

---

## What It Shows

### Micro Futures (always pinned at top)
- MES (Micro E-mini S&P 500)
- MNQ (Micro E-mini Nasdaq-100)
- MCL (Micro WTI Crude Oil)

Bid, ask, spread ($ and %), volume, and % change from prior close.

### S&P 500 Stocks (top 25 by liquidity score)
Ranked by **liquidity score** = dollar volume / (spread% + floor).
This rewards symbols that have both meaningful size *and* tight spreads --
volume alone can be misleading if the spread is 2%.

Columns: Symbol, Last, Bid, Ask, Spread $, Spread %, Volume, Dollar Volume, Chg %, Liquidity Score

Spread color coding:
- Green  : < 0.1%  (tight, tradeable)
- Yellow : 0.1-0.5% (moderate)
- Red    : > 0.5%  (wide, approach with caution)

---

## Requirements

- Python 3.11+
- IBKR TWS or IB Gateway running locally with API enabled
  - TWS paper trading port: 7497
  - TWS live port:          7496
  - IB Gateway paper port:  4002
- IBKR account with market data subscriptions for US equities and CME/NYMEX futures

---

## Installation

```bash
pip install -r requirements.txt
```

Note: `ibapi` must be installed from IBKR's official TWS API package.
Download from https://interactivebrokers.github.io and install with:
```bash
cd twsapi/source/pythonclient
python setup.py install
```

---

## Usage

### Live mode (requires active IBKR connection)
```bash
python main.py
```

### Demo mode (no IBKR needed -- great for testing during market hours)
```bash
python main.py --demo
```
Demo mode generates synthetic quotes with realistic price/spread/volume
ranges and updates them every 2 seconds so the full dashboard behavior
can be verified without a live connection.

### Stop
```
Ctrl+C
```

---

## Configuration

All tunable parameters are in `config.py`:

| Parameter            | Default | Description |
|----------------------|---------|-------------|
| IBKR_PORT            | 7497    | TWS paper port; change to 7496 for live |
| IBKR_CLIENT_ID       | 42      | Must be unique per simultaneous connection |
| REFRESH_INTERVAL_SEC | 60      | Dashboard data refresh cadence |
| IBKR_BATCH_SIZE      | 50      | Symbols per subscription batch |
| TOP_N_STOCKS         | 25      | Rows shown in stocks table |
| MIN_PRICE            | 5.0     | Filter out sub-$5 stocks |
| MAX_SPREAD_PCT       | 5.0     | Filter out symbols with absurd spreads |
| SPREAD_FLOOR         | 0.05    | Minimum spread % used in liquidity score denominator |

---

## Architecture

```
main.py          Entry point; live vs demo mode selection
scanner.py       IBKRScanner (EClient/EWrapper); quote cache; S&P 500 fetcher
dashboard.py     Rich live terminal UI; table builders; layout assembly
config.py        All constants and tunable parameters
```

Quote data flows: IBKR API callbacks -> IBKRScanner quote cache -> dashboard reads on each render tick.
Subscriptions are established in a background thread so the dashboard appears immediately.

---

## Session Detection

The dashboard automatically labels the current session:
- PRE-MARKET    04:00 - 09:30 ET
- REGULAR       09:30 - 16:00 ET
- POST-MARKET   16:00 - 20:00 ET
- CLOSED        all other times

Extended hours data requires that your IBKR market data subscriptions
include outside regular trading hours (IBKR calls this "outside RTH").

---

## Micro Futures Notes

Front-month contracts are requested by leaving `lastTradeDateOrContractMonth`
empty in the IBKR contract definition. Roll dates will be handled automatically.
MCL (Micro Crude) trades on NYMEX; MES and MNQ trade on CME Globex.
All three trade nearly 24 hours, making them useful liquidity benchmarks
even when equities are thin.
