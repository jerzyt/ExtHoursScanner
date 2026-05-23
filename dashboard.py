# dashboard.py
# Rich-based live terminal dashboard for the liquidity scanner.
#
# Keyboard controls (top-style):
#   s / S       cycle sort column forward / backward
#   n / p       next / previous page
#   +  / -      increase / decrease refresh rate
#   c           toggle CSV snapshot on/off
#   q / Ctrl-C  quit

import csv
import logging
import os
import platform
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

_IS_WINDOWS = platform.system() == "Windows" or sys.platform == "win32"

if _IS_WINDOWS:
    import msvcrt
else:
    import termios
    import tty

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich import box

import config
from scanner import Quote, current_session

log = logging.getLogger(__name__)

# -----------------------------------------------------------
# Sort definitions
# -----------------------------------------------------------

SORT_COLUMNS = [
    ("Liq. Score",  lambda q: q.liquidity_score),
    ("Dol. Vol",    lambda q: q.dollar_volume   or 0.0),
    ("Volume",      lambda q: q.volume          or 0.0),
    ("Spread %",    lambda q: -(q.spread_pct    or 999)),   # ascending = tightest first
    ("Chg %",       lambda q: q.change_pct      or 0.0),
    ("Symbol",      lambda q: q.symbol),
    ("Last",        lambda q: q.mid             or 0.0),
]

# Columns where lower is better (sort ascending)
SORT_ASCENDING = {"Spread %", "Symbol"}

# -----------------------------------------------------------
# Refresh rate options (seconds)
# -----------------------------------------------------------

REFRESH_RATES = [5, 10, 15, 30, 60, 120, 300]


# -----------------------------------------------------------
# Shared dashboard state  (written by key thread, read by render loop)
# -----------------------------------------------------------

@dataclass
class DashboardState:
    sort_idx:       int  = 0        # index into SORT_COLUMNS
    page:           int  = 0        # 0-based page number
    refresh_idx:    int  = 4        # index into REFRESH_RATES (default 60s)
    csv_enabled:    bool = False
    paused:         bool = False
    quit:           bool = False
    status_msg:     str  = ""       # one-line feedback shown in footer

    @property
    def page_size(self) -> int:
        return config.TOP_N_STOCKS

    @property
    def refresh_sec(self) -> int:
        return REFRESH_RATES[self.refresh_idx]

    @property
    def sort_name(self) -> str:
        return SORT_COLUMNS[self.sort_idx][0]

    @property
    def sort_key(self):
        return SORT_COLUMNS[self.sort_idx][1]

    @property
    def sort_reverse(self) -> bool:
        return self.sort_name not in SORT_ASCENDING


# -----------------------------------------------------------
# Keyboard input thread  (Unix raw-mode, one char at a time)
# -----------------------------------------------------------

def _getch() -> str:
    """Read one character from the terminal, cross-platform."""
    if _IS_WINDOWS:
        # msvcrt.getwch() works in Git Bash / cmd / PowerShell
        ch = msvcrt.getwch()
        # Arrow keys and special keys send a two-char sequence starting with
        # '\x00' or '\xe0' on Windows — consume and discard the second byte.
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()
            return ""
        return ch
    else:
        return sys.stdin.read(1)


def _keyboard_thread(state: DashboardState):
    """Read single keypresses without blocking the main loop."""
    if _IS_WINDOWS:
        # msvcrt works directly; no raw-mode setup needed
        try:
            while not state.quit:
                ch = _getch()
                _handle_key(ch, state)
        except Exception as e:
            log.error(f"Keyboard thread error: {e}")
    else:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            while not state.quit:
                ch = sys.stdin.read(1)
                _handle_key(ch, state)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _handle_key(ch: str, state: DashboardState):
    """Dispatch a single keypress to state mutations."""
    if ch in ("q", "Q", "\x03"):          # q or Ctrl-C
        state.quit = True
    elif ch == "s":
        state.sort_idx = (state.sort_idx + 1) % len(SORT_COLUMNS)
        state.page = 0
        state.status_msg = f"Sort: {state.sort_name}"
    elif ch == "S":
        state.sort_idx = (state.sort_idx - 1) % len(SORT_COLUMNS)
        state.page = 0
        state.status_msg = f"Sort: {state.sort_name}"
    elif ch == "n":
        state.page += 1
        state.status_msg = f"Page {state.page + 1}"
    elif ch == "p":
        state.page = max(0, state.page - 1)
        state.status_msg = f"Page {state.page + 1}"
    elif ch == "+":
        if state.refresh_idx > 0:
            state.refresh_idx -= 1
        state.status_msg = f"Refresh: {state.refresh_sec}s"
    elif ch == "-":
        if state.refresh_idx < len(REFRESH_RATES) - 1:
            state.refresh_idx += 1
        state.status_msg = f"Refresh: {state.refresh_sec}s"
    elif ch == "c":
        state.csv_enabled = not state.csv_enabled
        state.status_msg = f"CSV snapshots: {'ON' if state.csv_enabled else 'OFF'}"


# -----------------------------------------------------------
# CSV snapshot
# -----------------------------------------------------------

def _write_csv_snapshot(quotes: list[Quote]):
    """Write top stocks to snapshots/YYYYMMDD_HHMMSS.csv."""
    snap_dir = Path("snapshots")
    snap_dir.mkdir(exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = snap_dir / f"{ts}.csv"
    stocks = [
        q for q in quotes
        if not q.is_future
        and (q.mid or q.last) is not None
        and (q.mid or q.last or 0) >= config.MIN_PRICE
        and (q.spread_pct is None or q.spread_pct <= config.MAX_SPREAD_PCT)
    ]
    stocks.sort(key=lambda q: q.liquidity_score, reverse=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "last", "bid", "ask", "spread_abs",
                    "spread_pct", "volume", "dollar_volume", "change_pct",
                    "liquidity_score", "timestamp"])
        for q in stocks:
            w.writerow([
                q.symbol,
                q.last, q.bid, q.ask,
                round(q.spread_abs, 4)     if q.spread_abs    is not None else "",
                round(q.spread_pct, 4)     if q.spread_pct    is not None else "",
                int(q.volume)              if q.volume        is not None else "",
                round(q.dollar_volume, 0)  if q.dollar_volume is not None else "",
                round(q.change_pct, 4)     if q.change_pct    is not None else "",
                round(q.liquidity_score, 2),
                ts,
            ])
    log.info(f"CSV snapshot written: {path}")
    return path.name


# -----------------------------------------------------------
# Formatting helpers
# -----------------------------------------------------------

def _fmt_price(v: Optional[float], decimals: int = 2) -> str:
    return f"{v:,.{decimals}f}" if v is not None else "--"

def _fmt_dollar(v: Optional[float]) -> str:
    if v is None:
        return "--"
    if v >= 1_000_000:
        return f"${v/1_000_000:.1f}M"
    if v >= 1_000:
        return f"${v/1_000:.0f}K"
    return f"${v:.0f}"

def _fmt_pct(v: Optional[float], signed: bool = True) -> str:
    if v is None:
        return "--"
    sign = "+" if (signed and v > 0) else ""
    return f"{sign}{v:.2f}%"

def _fmt_score(v: float) -> str:
    if v >= 1_000_000:
        return f"{v/1_000_000:.1f}M"
    if v >= 1_000:
        return f"{v/1_000:.0f}K"
    return f"{v:.0f}"

def _change_color(v: Optional[float]) -> str:
    if v is None:
        return config.TABLE_STYLE_NEUTRAL
    if v > 0:
        return config.TABLE_STYLE_UP
    if v < 0:
        return config.TABLE_STYLE_DOWN
    return config.TABLE_STYLE_NEUTRAL

def _spread_color(v: Optional[float]) -> str:
    if v is None:
        return config.TABLE_STYLE_NEUTRAL
    if v < 0.1:
        return "bright_green"
    if v < 0.5:
        return "yellow"
    return "bright_red"


# -----------------------------------------------------------
# Session label
# -----------------------------------------------------------

SESSION_LABELS = {
    "pre":     "[bold yellow]PRE-MARKET[/]",
    "regular": "[bold green]REGULAR SESSION[/]",
    "post":    "[bold cyan]POST-MARKET[/]",
    "closed":  "[bold red]MARKET CLOSED[/]",
}


# -----------------------------------------------------------
# Table builders
# -----------------------------------------------------------

def _build_stocks_table(quotes: list[Quote], state: DashboardState) -> tuple[Table, int]:
    """Returns (table, total_pages)."""
    valid = [
        q for q in quotes
        if not q.is_future
        and (q.mid or q.last) is not None
        and (q.mid or q.last or 0) >= config.MIN_PRICE
        and (q.spread_pct is None or q.spread_pct <= config.MAX_SPREAD_PCT)
    ]

    valid.sort(key=state.sort_key, reverse=state.sort_reverse)

    page_size   = state.page_size
    total_pages = max(1, (len(valid) + page_size - 1) // page_size)
    page        = min(state.page, total_pages - 1)
    state.page  = page   # clamp in case data shrank
    page_data   = valid[page * page_size : (page + 1) * page_size]

    # Column headers — mark active sort with an arrow
    def _hdr(name: str) -> str:
        if name == state.sort_name:
            arrow = "▼" if state.sort_reverse else "▲"
            return f"{name} {arrow}"
        return name

    t = Table(
        box=box.SIMPLE_HEAVY,
        header_style=config.TABLE_STYLE_HEADER,
        show_edge=False,
        expand=True,
    )
    t.add_column(_hdr("Symbol"),     style="bold white",  width=8)
    t.add_column(_hdr("Last"),       justify="right",     width=8)
    t.add_column("Bid",              justify="right",     width=8)
    t.add_column("Ask",              justify="right",     width=8)
    t.add_column("Spread $",         justify="right",     width=9)
    t.add_column(_hdr("Spread %"),   justify="right",     width=9)
    t.add_column(_hdr("Volume"),     justify="right",     width=10)
    t.add_column(_hdr("Dol. Vol"),   justify="right",     width=10)
    t.add_column(_hdr("Chg %"),      justify="right",     width=8)
    t.add_column(_hdr("Liq. Score"), justify="right",     width=11)

    for q in page_data:
        spct = q.spread_pct
        chg  = q.change_pct
        t.add_row(
            q.symbol,
            _fmt_price(q.last),
            _fmt_price(q.bid),
            _fmt_price(q.ask),
            _fmt_price(q.spread_abs),
            Text(_fmt_pct(spct, signed=False), style=_spread_color(spct)),
            f"{int(q.volume):,}"      if q.volume  else "--",
            _fmt_dollar(q.dollar_volume),
            Text(_fmt_pct(chg),        style=_change_color(chg)),
            _fmt_score(q.liquidity_score),
        )

    if not page_data:
        t.add_row(*["--"] * 10)

    return t, total_pages


def _build_futures_table(quotes: list[Quote]) -> Table:
    futures = [q for q in quotes if q.is_future]

    t = Table(
        box=box.SIMPLE_HEAVY,
        header_style=config.TABLE_STYLE_HEADER,
        show_edge=False,
        expand=True,
    )
    t.add_column("Contract",   style=config.TABLE_STYLE_FUTURES, width=28)
    t.add_column("Symbol",     style="bold white",  width=6)
    t.add_column("Last",       justify="right",     width=10)
    t.add_column("Bid",        justify="right",     width=10)
    t.add_column("Ask",        justify="right",     width=10)
    t.add_column("Spread $",   justify="right",     width=10)
    t.add_column("Spread %",   justify="right",     width=9)
    t.add_column("Volume",     justify="right",     width=10)
    t.add_column("Chg %",      justify="right",     width=8)

    for q in futures:
        spct = q.spread_pct
        chg  = q.change_pct
        t.add_row(
            q.description,
            q.symbol,
            _fmt_price(q.last, decimals=2),
            _fmt_price(q.bid,  decimals=2),
            _fmt_price(q.ask,  decimals=2),
            _fmt_price(q.spread_abs, decimals=3),
            Text(_fmt_pct(spct, signed=False), style=_spread_color(spct)),
            f"{int(q.volume):,}" if q.volume else "--",
            Text(_fmt_pct(chg),  style=_change_color(chg)),
        )

    if not futures:
        t.add_row(*["--"] * 9)

    return t


# -----------------------------------------------------------
# Layout assembly
# -----------------------------------------------------------

def _build_layout(scanner, state: DashboardState, total_pages: int) -> Layout:
    now     = datetime.now(config.ET)
    session = current_session(now)
    quotes  = scanner.get_quotes()

    stocks_table, total_pages_actual = _build_stocks_table(quotes, state)

    # Header
    session_label = SESSION_LABELS.get(session, session.upper())
    ts = now.strftime("%Y-%m-%d  %H:%M:%S ET")
    n_subscribed = len(quotes)
    header_content = (
        f"[bold]{config.DASHBOARD_TITLE}[/]    "
        f"{session_label}    "
        f"[dim]{ts}[/]    "
        f"[dim]Subscribed: {n_subscribed} symbols[/]"
    )

    # Footer: controls + status
    csv_indicator = "[green]CSV:ON[/]" if state.csv_enabled else "[dim]CSV:OFF[/]"
    footer_lines = [
        f" [dim]Sort:[/] [bold]{state.sort_name}[/]  "
        f"[dim]Page:[/] [bold]{state.page + 1}/{total_pages_actual}[/]  "
        f"[dim]Refresh:[/] [bold]{state.refresh_sec}s[/]  "
        f"{csv_indicator}",
        f" [dim]s/S=sort  n/p=page  +/-=refresh  c=csv  q=quit[/]"
        + (f"   [bold yellow]{state.status_msg}[/]" if state.status_msg else ""),
    ]

    layout = Layout()
    layout.split_column(
        Layout(name="header",  size=3),
        Layout(name="futures", size=12),
        Layout(name="divider", size=1),
        Layout(name="stocks",  ratio=1),
        Layout(name="footer",  size=3),
    )

    layout["header"].update(Panel(header_content, style="on grey11", padding=(0, 1)))
    layout["futures"].update(
        Panel(
            _build_futures_table(quotes),
            title="[bold #CFA76B] Micro Futures [/]",
            border_style="#CFA76B",
            padding=(0, 1),
        )
    )
    layout["divider"].update(
        Text(
            f" Top S&P 500  —  sorted by {state.sort_name}  "
            f"—  page {state.page + 1} of {total_pages_actual}  "
            f"—  showing {config.TOP_N_STOCKS} per page",
            style="dim italic", justify="center",
        )
    )
    layout["stocks"].update(
        Panel(
            stocks_table,
            title="[bold #CF8A23] S&P 500 Extended Hours [/]",
            border_style="#CF8A23",
            padding=(0, 1),
        )
    )
    layout["footer"].update(
        Panel(
            "\n".join(footer_lines),
            style="on grey11",
            padding=(0, 1),
        )
    )
    return layout, total_pages_actual


# -----------------------------------------------------------
# Main loop
# -----------------------------------------------------------

def run_dashboard(scanner, state: DashboardState):
    console = Console()
    total_pages = 1
    last_csv_time = 0.0
    last_refresh = 0.0

    # Start keyboard listener thread
    kb_thread = threading.Thread(target=_keyboard_thread, args=(state,), daemon=True)
    kb_thread.start()

    with Live(
        console=console,
        refresh_per_second=1,
        screen=True,
    ) as live:
        while not state.quit:
            now = time.time()

            # CSV snapshot on each re-rank cycle (if enabled)
            if state.csv_enabled and (now - last_csv_time) >= state.refresh_sec:
                try:
                    fname = _write_csv_snapshot(scanner.get_quotes())
                    state.status_msg = f"Saved {fname}"
                    last_csv_time = now
                except Exception as e:
                    log.error(f"CSV snapshot failed: {e}")

            layout, total_pages = _build_layout(scanner, state, total_pages)
            live.update(layout)
            time.sleep(1)

    # Restore terminal just in case (keyboard thread also does this on exit)
    log.info("Dashboard exited.")
