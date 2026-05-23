# config.py
# All tunable constants for the Extended Hours Scanner.

from zoneinfo import ZoneInfo

# -----------------------------------------------------------
# Timezone
# -----------------------------------------------------------
ET = ZoneInfo("America/New_York")

# -----------------------------------------------------------
# IBKR connection
# -----------------------------------------------------------
IBKR_HOST        = "127.0.0.1"
IBKR_PORT        = 7497          # 7497 = TWS paper, 7496 = TWS live, 4002 = Gateway paper
IBKR_CLIENT_ID   = 42

# -----------------------------------------------------------
# Session windows (ET wall clock, half-open: [start, end))
# -----------------------------------------------------------
PRE_MARKET_START  = (4,  0)   # 04:00 ET
PRE_MARKET_END    = (9, 30)   # 09:30 ET
POST_MARKET_START = (16, 0)   # 16:00 ET
POST_MARKET_END   = (20, 0)   # 20:00 ET
REGULAR_START     = (9, 30)
REGULAR_END       = (16, 0)

# -----------------------------------------------------------
# Scanning
# -----------------------------------------------------------
REFRESH_INTERVAL_SEC  = 60       # dashboard refresh cadence
IBKR_BATCH_SIZE       = 50       # concurrent market data subscriptions
IBKR_BATCH_DELAY_SEC  = 2.0      # pause between batches to respect rate limits
TOP_N_STOCKS          = 25       # rows shown in the stocks table
MIN_PRICE             = 5.0      # filter out penny stocks
MAX_SPREAD_PCT        = 5.0      # filter out symbols with absurd spreads

# -----------------------------------------------------------
# Liquidity score formula
#   score = dollar_volume / (spread_pct + SPREAD_FLOOR)
# Higher score = more liquid.  SPREAD_FLOOR prevents /0 and
# stops unrealistically tight quotes from dominating.
# -----------------------------------------------------------
SPREAD_FLOOR = 0.05              # minimum spread % used in denominator

# -----------------------------------------------------------
# Micro futures contracts
# Format: (localSymbol, exchange, currency, description)
# Front month is resolved at runtime; adjust expiry as needed.
# -----------------------------------------------------------
MICRO_FUTURES = [
    ("MES", "CME",   "USD", "Micro E-mini S&P 500"),
    ("MNQ", "CME",   "USD", "Micro E-mini Nasdaq-100"),
    ("MCL", "NYMEX", "USD", "Micro WTI Crude Oil"),
]

# -----------------------------------------------------------
# Display
# -----------------------------------------------------------
DASHBOARD_TITLE      = "Extended Hours Liquidity Scanner"
TABLE_STYLE_HEADER   = "bold #CF8A23"
TABLE_STYLE_UP       = "#B84100"
TABLE_STYLE_DOWN     = "#CFA76B"
TABLE_STYLE_NEUTRAL  = "white"
TABLE_STYLE_FUTURES  = "bold #CFA76B"
