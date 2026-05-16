"""
TradeSniper AI - Central configuration.
All tuneable parameters live here. Edit freely; never hardcode in other modules.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Mode control  (NEVER enable LIVE_MODE without reading the risk warnings)
# ---------------------------------------------------------------------------
LIVE_MODE = False           # True = real money. Default: False (paper)
MANUAL_APPROVAL = False     # True = print signal and wait for user [y/n]
PAPER_MODE = not LIVE_MODE  # Derived; do not edit directly

# ---------------------------------------------------------------------------
# Alpaca credentials (loaded from .env)
# ---------------------------------------------------------------------------
if LIVE_MODE:
    ALPACA_API_KEY    = os.getenv("ALPACA_LIVE_API_KEY", "")
    ALPACA_SECRET_KEY = os.getenv("ALPACA_LIVE_SECRET_KEY", "")
    ALPACA_BASE_URL   = os.getenv("ALPACA_LIVE_BASE_URL", "https://api.alpaca.markets")
else:
    ALPACA_API_KEY    = os.getenv("ALPACA_API_KEY", "")
    ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY", "")
    ALPACA_BASE_URL   = os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")

NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")

# ---------------------------------------------------------------------------
# Watchlist
# ---------------------------------------------------------------------------
WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL",
    "META", "TSLA", "AMD", "NFLX", "SPY",
]

# Market-regime tickers
REGIME_TICKERS = ["SPY", "QQQ"]

# ---------------------------------------------------------------------------
# Strategy signal thresholds
# ---------------------------------------------------------------------------
RSI_MIN          = 45      # RSI lower bound for long entries
RSI_MAX          = 70      # RSI upper bound for long entries
REL_VOLUME_MIN   = 1.5     # Minimum relative volume vs 20-day avg
EMA_PERIOD       = 20      # EMA used for trend filter
SMA_PERIOD       = 50      # SMA used for regime context
VWAP_TOLERANCE   = 0.002   # Price must be above VWAP by this fraction
RESISTANCE_LOOKBACK = 20   # Bars to look back for resistance detection
SUPPORT_LOOKBACK    = 20   # Bars to look back for support detection
BREAKOUT_CONFIRM    = 2    # Number of closes above resistance to confirm break
MIN_RR_RATIO        = 2.0  # Minimum risk-to-reward to take a trade
MAX_SPREAD_PCT      = 0.003  # Max bid-ask spread as fraction of price

# ---------------------------------------------------------------------------
# Risk parameters
# ---------------------------------------------------------------------------
MAX_RISK_PER_TRADE_PCT  = 0.01    # 1% of account equity per trade
DAILY_MAX_LOSS_PCT      = 0.03    # 3% daily drawdown kills trading for the day
CONSECUTIVE_LOSS_LIMIT  = 3       # Stop trading after N losses in a row
MAX_TRADES_PER_DAY      = 10      # Hard cap on trade count per session
MAX_POSITION_PCT        = 0.10    # Max 10% of equity in one position
MIN_POSITION_SIZE       = 1       # Minimum shares

# ---------------------------------------------------------------------------
# Regime filter
# ---------------------------------------------------------------------------
REGIME_EMA_FAST  = 9
REGIME_EMA_SLOW  = 21
# Acceptable regimes: "bullish", "neutral", "bearish"
ALLOWED_REGIMES  = {"bullish", "neutral"}

# ---------------------------------------------------------------------------
# News sentiment
# ---------------------------------------------------------------------------
NEWS_LOOKBACK_HOURS     = 4      # Hours of news to consider
NEWS_NEGATIVE_THRESHOLD = -0.3   # Compound score below this blocks trades
NEWS_MAX_ARTICLES       = 10     # Articles fetched per symbol

# ---------------------------------------------------------------------------
# Market hours (Eastern Time)
# ---------------------------------------------------------------------------
MARKET_OPEN_HOUR    = 9
MARKET_OPEN_MINUTE  = 30
MARKET_CLOSE_HOUR   = 16
MARKET_CLOSE_MINUTE = 0
PREMARKET_BUFFER_MINUTES = 5   # Don't trade in the first N minutes

# ---------------------------------------------------------------------------
# Data settings
# ---------------------------------------------------------------------------
INTRADAY_TIMEFRAME   = "5Min"  # Bar resolution for intraday signals
INTRADAY_LIMIT       = 100     # Number of bars to fetch
DAILY_LIMIT          = 60      # Daily bars for regime / relative-volume calc

# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
STATUS_INTERVAL_SECONDS = 5    # How often to refresh the status print

# ---------------------------------------------------------------------------
# Logging / journal paths
# ---------------------------------------------------------------------------
LOG_DIR      = "logs"
JOURNAL_CSV  = "journals/trade_journal.csv"
JOURNAL_DB   = "journals/trade_journal.db"

# ---------------------------------------------------------------------------
# Backtester
# ---------------------------------------------------------------------------
BACKTEST_START = "2024-01-01"
BACKTEST_END   = "2024-12-31"
BACKTEST_INITIAL_CAPITAL = 100_000.0
