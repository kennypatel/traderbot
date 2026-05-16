"""
Shared utilities: logging setup, timezone helpers, formatting.
"""

import logging
import os
import sys
from datetime import datetime, time
from zoneinfo import ZoneInfo

import config

EASTERN = ZoneInfo("America/New_York")


def setup_logger(name: str = "trade_sniper") -> logging.Logger:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler — INFO and above
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # File handler — DEBUG and above (full decision log)
    log_file = os.path.join(
        config.LOG_DIR,
        f"trade_sniper_{datetime.now().strftime('%Y%m%d')}.log",
    )
    fh = logging.FileHandler(log_file)
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    return logger


log = setup_logger()


def now_eastern() -> datetime:
    return datetime.now(tz=EASTERN)


def is_market_open() -> bool:
    now = now_eastern()
    if now.weekday() >= 5:  # Saturday or Sunday
        return False
    market_open  = time(config.MARKET_OPEN_HOUR,  config.MARKET_OPEN_MINUTE)
    market_close = time(config.MARKET_CLOSE_HOUR, config.MARKET_CLOSE_MINUTE)
    return market_open <= now.time() < market_close


def minutes_since_open() -> int:
    now = now_eastern()
    open_time = now.replace(
        hour=config.MARKET_OPEN_HOUR,
        minute=config.MARKET_OPEN_MINUTE,
        second=0,
        microsecond=0,
    )
    delta = now - open_time
    return max(0, int(delta.total_seconds() // 60))


def fmt_currency(value: float) -> str:
    return f"${value:,.2f}"


def fmt_pct(value: float) -> str:
    return f"{value * 100:.2f}%"


def fmt_signal(signal: dict) -> str:
    """Pretty-print a trade signal dict."""
    lines = [
        "",
        "=" * 60,
        f"  TRADE SIGNAL — {signal.get('mode', 'PAPER').upper()} MODE",
        "=" * 60,
        f"  Ticker        : {signal.get('symbol')}",
        f"  Direction     : {signal.get('direction', 'LONG')}",
        f"  Entry         : {fmt_currency(signal.get('entry', 0))}",
        f"  Stop Loss     : {fmt_currency(signal.get('stop_loss', 0))}",
        f"  Target        : {fmt_currency(signal.get('target', 0))}",
        f"  Position Size : {signal.get('position_size', 0)} shares",
        f"  Dollar Risk   : {fmt_currency(signal.get('risk_amount', 0))}",
        f"  R:R Ratio     : {signal.get('rr_ratio', 0):.2f}",
        f"  Setup Reason  : {signal.get('setup_reason', '')}",
        f"  Market Regime : {signal.get('market_regime', '')}",
        f"  News Sentiment: {signal.get('news_sentiment', 'N/A')}",
        f"  Invalidation  : {signal.get('invalidation', '')}",
        f"  Mode          : {signal.get('mode', 'paper')}",
        "=" * 60,
        "",
    ]
    return "\n".join(lines)
