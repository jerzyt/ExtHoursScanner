# main.py
# Entry point for the Extended Hours Liquidity Scanner.
#
# Usage:
#   python main.py              # live mode (connects to IBKR)
#   python main.py --demo       # demo mode (random data, no IBKR needed)
#   python main.py --port 7496  # override default port

import argparse
import logging
import logging.handlers
import random
import sys
import threading
import time

import config
from scanner import IBKRScanner, Quote, fetch_sp500_symbols, current_session
from dashboard import run_dashboard, DashboardState

_log_handler = logging.handlers.RotatingFileHandler(
    "scanner.log",
    maxBytes=1 * 1024 * 1024,  # 1 MB
    backupCount=1,
)
_log_handler.setFormatter(logging.Formatter(
    fmt="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
))
logging.basicConfig(level=logging.INFO, handlers=[_log_handler])
log = logging.getLogger(__name__)


# -----------------------------------------------------------
# Demo mode: inject synthetic quotes so the dashboard can be
# tested any time of day without an active IBKR connection.
# -----------------------------------------------------------

DEMO_SYMBOLS = [
    "AAPL", "MSFT", "NVDA", "AMZN", "META",
    "GOOGL", "TSLA", "JPM", "V", "UNH",
    "XOM", "LLY", "JNJ", "WMT", "PG",
    "MA", "HD", "MRK", "AVGO", "CVX",
    "ABBV", "COST", "PEP", "AMD", "ADBE",
]

def _demo_quote(symbol: str, is_future: bool = False) -> Quote:
    base   = random.uniform(50, 800) if not is_future else random.uniform(3000, 20000)
    spread = random.uniform(0.01, 1.5)
    bid    = base
    ask    = base + spread
    vol    = random.randint(1_000, 500_000)
    prev   = base * random.uniform(0.95, 1.05)
    q = Quote(
        symbol=symbol,
        description=symbol,
        bid=round(bid, 2),
        ask=round(ask, 2),
        last=round((bid + ask) / 2, 2),
        volume=float(vol),
        prev_close=round(prev, 2),
        is_future=is_future,
    )
    return q

class DemoScanner:
    """Drop-in replacement for IBKRScanner that serves random data."""

    def __init__(self):
        self._quotes: list[Quote] = []
        self._running = False

    def start(self):
        for sym in DEMO_SYMBOLS:
            self._quotes.append(_demo_quote(sym))
        for sym, _, _, desc in config.MICRO_FUTURES:
            q = _demo_quote(sym, is_future=True)
            q.description = desc
            self._quotes.append(q)

        self._running = True
        t = threading.Thread(target=self._update_loop, daemon=True)
        t.start()

    def _update_loop(self):
        while self._running:
            for q in self._quotes:
                drift = random.uniform(-0.003, 0.003)
                if q.bid:
                    q.bid  = round(q.bid  * (1 + drift), 2)
                    q.ask  = round(q.ask  * (1 + drift), 2)
                    q.last = round((q.bid + q.ask) / 2, 2)
                if q.volume:
                    q.volume = max(0, q.volume + random.randint(-500, 2000))
            time.sleep(2)

    def get_quotes(self)  -> list[Quote]: return list(self._quotes)
    def get_stocks(self)  -> list[Quote]: return [q for q in self._quotes if not q.is_future]
    def get_futures(self) -> list[Quote]: return [q for q in self._quotes if q.is_future]
    def cancel_all(self): self._running = False


# -----------------------------------------------------------
# Live mode
# -----------------------------------------------------------

def run_live(port: int):
    log.info(f"Starting Extended Hours Liquidity Scanner (live mode, port {port}).")

    scanner = IBKRScanner()
    try:
        scanner.connect_and_run(port=port)
    except ConnectionError as e:
        log.error(str(e))
        log.error("Check that TWS or IB Gateway is running and API connections are enabled.")
        sys.exit(1)

    try:
        symbols = fetch_sp500_symbols()
    except Exception as e:
        log.error(f"Failed to fetch S&P 500 symbols: {e}")
        sys.exit(1)

    def subscribe():
        scanner.subscribe_futures()
        scanner.subscribe_stocks_batched(symbols)
        log.info("All subscriptions active.")

    sub_thread = threading.Thread(target=subscribe, daemon=True)
    sub_thread.start()

    state = DashboardState()
    try:
        run_dashboard(scanner, state)
    except KeyboardInterrupt:
        log.info("Shutting down.")
    finally:
        scanner.cancel_all()
        scanner.disconnect()


# -----------------------------------------------------------
# Entry point
# -----------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Extended Hours Liquidity Scanner")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run in demo mode with synthetic data (no IBKR connection required)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=config.IBKR_PORT,
        help=f"IBKR TWS/Gateway port (default: {config.IBKR_PORT}). "
             "Common: 7497=TWS paper, 7496=TWS live, 4002=Gateway paper, 4001=Gateway live",
    )
    args = parser.parse_args()

    if args.demo:
        log.info("Starting in DEMO mode (synthetic data).")
        scanner = DemoScanner()
        scanner.start()
        state = DashboardState()
        try:
            run_dashboard(scanner, state)
        except KeyboardInterrupt:
            log.info("Shutting down.")
        finally:
            scanner.cancel_all()
    else:
        run_live(port=args.port)


if __name__ == "__main__":
    main()
