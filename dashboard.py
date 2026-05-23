# dashboard.py
# Rich-based live terminal dashboard for the liquidity scanner.

from datetime import datetime
from typing import Optional

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich import box

import config
from scanner import IBKRScanner, Quote, current_session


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
    """Color-code spread: green tight, yellow moderate, red wide."""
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

def _build_stocks_table(quotes: list[Quote]) -> Table:
    # Filter: must have a price and pass basic sanity checks
    valid = [
        q for q in quotes
        if not q.is_future
        and (q.mid or q.last) is not None
        and (q.mid or q.last or 0) >= config.MIN_PRICE
        and (q.spread_pct is None or q.spread_pct <= config.MAX_SPREAD_PCT)
    ]

    # Sort by liquidity score descending
    valid.sort(key=lambda q: q.liquidity_score, reverse=True)
    top = valid[:config.TOP_N_STOCKS]

    t = Table(
        box=box.SIMPLE_HEAVY,
        header_style=config.TABLE_STYLE_HEADER,
        show_edge=False,
        expand=True,
    )
    t.add_column("Symbol",     style="bold white",  width=8)
    t.add_column("Last",       justify="right",     width=8)
    t.add_column("Bid",        justify="right",     width=8)
    t.add_column("Ask",        justify="right",     width=8)
    t.add_column("Spread $",   justify="right",     width=9)
    t.add_column("Spread %",   justify="right",     width=9)
    t.add_column("Volume",     justify="right",     width=10)
    t.add_column("Dol. Vol",   justify="right",     width=10)
    t.add_column("Chg %",      justify="right",     width=8)
    t.add_column("Liq. Score", justify="right",     width=11)

    for q in top:
        spct  = q.spread_pct
        chg   = q.change_pct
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

    if not top:
        t.add_row(*["--"] * 10)

    return t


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

def _build_header(session: str, now: datetime, n_subscribed: int) -> Panel:
    session_label = SESSION_LABELS.get(session, session.upper())
    ts = now.strftime("%Y-%m-%d  %H:%M:%S ET")
    content = (
        f"[bold]{config.DASHBOARD_TITLE}[/]    "
        f"{session_label}    "
        f"[dim]{ts}[/]    "
        f"[dim]Subscribed: {n_subscribed} symbols[/]"
    )
    return Panel(content, style="on grey11", padding=(0, 1))


def _build_layout(scanner: IBKRScanner) -> Layout:
    now     = datetime.now(config.ET)
    session = current_session(now)
    quotes  = scanner.get_quotes()

    layout = Layout()
    layout.split_column(
        Layout(name="header",  size=3),
        Layout(name="futures", size=12),
        Layout(name="divider", size=1),
        Layout(name="stocks",  ratio=1),
        Layout(name="footer",  size=2),
    )

    layout["header"].update(
        _build_header(session, now, len(quotes))
    )
    layout["futures"].update(
        Panel(
            _build_futures_table(quotes),
            title="[bold #CFA76B] Micro Futures [/]",
            border_style="#CFA76B",
            padding=(0, 1),
        )
    )
    layout["divider"].update(
        Text(" Top S&P 500 by Liquidity Score  "
             "(dollar volume / spread%)  "
             f"— showing top {config.TOP_N_STOCKS}",
             style="dim italic", justify="center")
    )
    layout["stocks"].update(
        Panel(
            _build_stocks_table(quotes),
            title="[bold #CF8A23] S&P 500 Extended Hours [/]",
            border_style="#CF8A23",
            padding=(0, 1),
        )
    )
    layout["footer"].update(
        Text(
            " Spread color:  [bright_green]<0.1%  tight[/]   "
            "[yellow]0.1-0.5%  moderate[/]   "
            "[bright_red]>0.5%  wide[/]   "
            " | Liq. Score = dollar vol / (spread% + "
            f"{config.SPREAD_FLOOR})",
            justify="left",
            style="dim",
        )
    )
    return layout


# -----------------------------------------------------------
# Main loop
# -----------------------------------------------------------

def run_dashboard(scanner: IBKRScanner):
    console = Console()
    with Live(
        console=console,
        refresh_per_second=1,
        screen=True,
    ) as live:
        while True:
            try:
                live.update(_build_layout(scanner))
            except Exception as e:
                log.error(f"Dashboard render error: {e}")
            time_to_sleep = config.REFRESH_INTERVAL_SEC
            # Use sub-second ticks so the clock display stays live
            # while data only re-ranks every REFRESH_INTERVAL_SEC
            import time as _time
            _time.sleep(1)


# Allow running the dashboard at 1-second visual cadence while
# the underlying data refreshes at REFRESH_INTERVAL_SEC.
# The scanner's quote cache updates continuously via IBKR callbacks
# so the dashboard always shows the freshest data available.
