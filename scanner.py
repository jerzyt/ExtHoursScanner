# scanner.py
# IBKR API wrapper: connects, fetches S&P 500 components,
# subscribes to market data, and maintains a live quote cache.

import threading
import time
import logging
from datetime import datetime
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd
import requests
from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract
from ibapi.common import TickerId, TickAttrib

import config

log = logging.getLogger(__name__)


# -----------------------------------------------------------
# Quote dataclass
# -----------------------------------------------------------

@dataclass
class Quote:
    symbol:       str
    description:  str
    bid:          Optional[float] = None
    ask:          Optional[float] = None
    last:         Optional[float] = None
    volume:       Optional[float] = None   # shares (ext hours)
    prev_close:   Optional[float] = None
    is_future:    bool = False

    @property
    def mid(self) -> Optional[float]:
        if self.bid and self.ask:
            return (self.bid + self.ask) / 2
        return self.last

    @property
    def spread_abs(self) -> Optional[float]:
        if self.bid and self.ask:
            return self.ask - self.bid
        return None

    @property
    def spread_pct(self) -> Optional[float]:
        m = self.mid
        s = self.spread_abs
        if m and s and m > 0:
            return (s / m) * 100
        return None

    @property
    def dollar_volume(self) -> Optional[float]:
        p = self.mid or self.last
        if p and self.volume:
            return p * self.volume
        return None

    @property
    def liquidity_score(self) -> float:
        dv = self.dollar_volume
        sp = self.spread_pct
        if dv and sp is not None:
            return dv / (sp + config.SPREAD_FLOOR)
        return 0.0

    @property
    def change_pct(self) -> Optional[float]:
        p = self.mid or self.last
        if p and self.prev_close and self.prev_close > 0:
            return ((p - self.prev_close) / self.prev_close) * 100
        return None


# -----------------------------------------------------------
# IBKR API client
# -----------------------------------------------------------

class IBKRScanner(EWrapper, EClient):

    def __init__(self):
        EWrapper.__init__(self)
        EClient.__init__(self, self)

        self._lock         = threading.Lock()
        self._quotes: dict[int, Quote] = {}     # req_id -> Quote
        self._req_map: dict[str, int] = {}       # symbol -> req_id
        self._next_req_id  = 1000
        self._connected    = threading.Event()
        self._req_id_ready = threading.Event()

    # ---- Connection ----------------------------------------

    def connect_and_run(self):
        self.connect(config.IBKR_HOST, config.IBKR_PORT, config.IBKR_CLIENT_ID)
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()
        if not self._connected.wait(timeout=10):
            raise ConnectionError("Timed out connecting to IBKR. Is TWS/Gateway running?")
        log.info("Connected to IBKR.")

    def nextValidId(self, orderId: int):
        self._next_req_id = orderId
        self._connected.set()
        self._req_id_ready.set()

    def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson="", extraInfo=""):
        # 2104/2106/2158 are informational market data farm messages, not errors
        if errorCode in (2104, 2106, 2158, 2119):
            return
        log.warning(f"IBKR error [{errorTime}] reqId={reqId}: {errorString}")

    # ---- Market data callbacks -----------------------------

    def tickPrice(self, reqId: TickerId, tickType: int, price: float, attrib: TickAttrib):
        with self._lock:
            q = self._quotes.get(reqId)
            if not q:
                return
            # TickType refs: 1=bid, 2=ask, 4=last, 9=close(prev)
            if tickType == 1 and price > 0:
                q.bid = price
            elif tickType == 2 and price > 0:
                q.ask = price
            elif tickType == 4 and price > 0:
                q.last = price
            elif tickType == 9 and price > 0:
                q.prev_close = price

    def tickSize(self, reqId: TickerId, tickType: int, size: float):
        with self._lock:
            q = self._quotes.get(reqId)
            if not q:
                return
            # TickType 8 = volume (shares today incl ext hours)
            if tickType == 8 and size >= 0:
                q.volume = float(size)

    # ---- Contract helpers ----------------------------------

    def _next_id(self) -> int:
        rid = self._next_req_id
        self._next_req_id += 1
        return rid

    @staticmethod
    def _stock_contract(symbol: str) -> Contract:
        c = Contract()
        c.symbol   = symbol
        c.secType  = "STK"
        c.exchange = "SMART"
        c.currency = "USD"
        return c

    @staticmethod
    def _futures_contract(symbol: str, exchange: str, currency: str) -> Contract:
        c = Contract()
        c.symbol   = symbol
        c.secType  = "FUT"
        c.exchange = exchange
        c.currency = currency
        c.lastTradeDateOrContractMonth = ""  # empty = front month
        return c

    # ---- Subscription management ---------------------------

    def subscribe(self, contract: Contract, description: str, is_future: bool = False):
        rid = self._next_id()
        symbol = contract.symbol
        with self._lock:
            self._quotes[rid] = Quote(symbol=symbol, description=description, is_future=is_future)
            self._req_map[symbol] = rid
        # genericTickList "233" includes RT volume; empty string for futures
        generic = "233" if not is_future else ""
        self.reqMktData(rid, contract, generic, False, False, [])
        return rid

    def subscribe_stocks_batched(self, symbols: list[str]):
        """Subscribe to S&P 500 stocks in batches to respect IBKR rate limits."""
        for i in range(0, len(symbols), config.IBKR_BATCH_SIZE):
            batch = symbols[i : i + config.IBKR_BATCH_SIZE]
            for sym in batch:
                self.subscribe(self._stock_contract(sym), sym)
            log.info(f"Subscribed batch {i//config.IBKR_BATCH_SIZE + 1} "
                     f"({len(batch)} symbols)")
            if i + config.IBKR_BATCH_SIZE < len(symbols):
                time.sleep(config.IBKR_BATCH_DELAY_SEC)

    def subscribe_futures(self):
        for sym, exch, curr, desc in config.MICRO_FUTURES:
            self.subscribe(self._futures_contract(sym, exch, curr), desc, is_future=True)
            log.info(f"Subscribed future: {sym}")
            time.sleep(0.2)

    def cancel_all(self):
        with self._lock:
            for rid in list(self._quotes.keys()):
                self.cancelMktData(rid)
            self._quotes.clear()
            self._req_map.clear()

    # ---- Data access ---------------------------------------

    def get_quotes(self) -> list[Quote]:
        with self._lock:
            return list(self._quotes.values())

    def get_stocks(self) -> list[Quote]:
        with self._lock:
            return [q for q in self._quotes.values() if not q.is_future]

    def get_futures(self) -> list[Quote]:
        with self._lock:
            return [q for q in self._quotes.values() if q.is_future]


# -----------------------------------------------------------
# S&P 500 symbol list
# -----------------------------------------------------------

def fetch_sp500_symbols() -> list[str]:
    """Fetch current S&P 500 components from Wikipedia."""
    log.info("Fetching S&P 500 symbol list from Wikipedia...")
    url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ext-hours-scanner/1.0)"}
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()
    tables = pd.read_html(resp.text)
    df = tables[0]
    symbols = df["Symbol"].tolist()
    # IBKR uses '.' not '-' for some symbols (e.g. BRK.B not BRK-B)
    symbols = [s.replace("-", ".") for s in symbols]
    # Filter out anything above MIN_PRICE — can't do it here without
    # prices, but filter obvious non-starters (e.g. very long tickers)
    symbols = [s for s in symbols if len(s) <= 5]
    log.info(f"Loaded {len(symbols)} S&P 500 symbols.")
    return symbols


# -----------------------------------------------------------
# Session detection
# -----------------------------------------------------------

def current_session(now: Optional[datetime] = None) -> str:
    """Returns 'pre', 'regular', 'post', or 'closed'."""
    if now is None:
        now = datetime.now(config.ET)
    t = (now.hour, now.minute)

    def between(t, start, end):
        return start <= t < end

    if between(t, config.PRE_MARKET_START,  config.PRE_MARKET_END):
        return "pre"
    if between(t, config.REGULAR_START,     config.REGULAR_END):
        return "regular"
    if between(t, config.POST_MARKET_START, config.POST_MARKET_END):
        return "post"
    return "closed"
