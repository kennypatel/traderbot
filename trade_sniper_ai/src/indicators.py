"""
Technical indicators — all functions accept a pandas DataFrame with columns
[open, high, low, close, volume] and return a scalar or Series.
No side effects; purely functional.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import config


# ---------------------------------------------------------------------------
# Moving averages
# ---------------------------------------------------------------------------

def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


# ---------------------------------------------------------------------------
# RSI
# ---------------------------------------------------------------------------

def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain  = delta.clip(lower=0)
    loss  = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


# ---------------------------------------------------------------------------
# VWAP  (intraday — resets each session)
# ---------------------------------------------------------------------------

def vwap(df: pd.DataFrame) -> pd.Series:
    """
    Typical-price VWAP anchored to the start of the provided DataFrame.
    Works correctly when df contains only today's intraday bars.
    """
    typical = (df["high"] + df["low"] + df["close"]) / 3
    cumulative_tp_vol = (typical * df["volume"]).cumsum()
    cumulative_vol    = df["volume"].cumsum()
    return cumulative_tp_vol / cumulative_vol.replace(0, np.nan)


# ---------------------------------------------------------------------------
# Volume average & relative volume
# ---------------------------------------------------------------------------

def volume_average(df: pd.DataFrame, period: int = 20) -> pd.Series:
    return df["volume"].rolling(window=period, min_periods=1).mean()


def relative_volume(df: pd.DataFrame, period: int = 20) -> pd.Series:
    avg = volume_average(df, period)
    return df["volume"] / avg.replace(0, np.nan)


# ---------------------------------------------------------------------------
# Support & Resistance
# ---------------------------------------------------------------------------

def _local_maxima(series: pd.Series, order: int = 2) -> pd.Series:
    """Boolean mask of local maxima within `order` bars."""
    result = pd.Series(False, index=series.index)
    for i in range(order, len(series) - order):
        window = series.iloc[i - order: i + order + 1]
        if series.iloc[i] == window.max():
            result.iloc[i] = True
    return result


def _local_minima(series: pd.Series, order: int = 2) -> pd.Series:
    result = pd.Series(False, index=series.index)
    for i in range(order, len(series) - order):
        window = series.iloc[i - order: i + order + 1]
        if series.iloc[i] == window.min():
            result.iloc[i] = True
    return result


def resistance_levels(df: pd.DataFrame, lookback: int = config.RESISTANCE_LOOKBACK) -> list[float]:
    """Return sorted list of recent resistance levels (highs at local maxima)."""
    tail = df.tail(lookback)
    highs = tail["high"]
    mask  = _local_maxima(highs)
    levels = sorted(highs[mask].dropna().tolist(), reverse=True)
    return levels


def support_levels(df: pd.DataFrame, lookback: int = config.SUPPORT_LOOKBACK) -> list[float]:
    """Return sorted list of recent support levels (lows at local minima)."""
    tail = df.tail(lookback)
    lows = tail["low"]
    mask = _local_minima(lows)
    levels = sorted(lows[mask].dropna().tolist())
    return levels


def nearest_resistance(df: pd.DataFrame, price: float) -> float | None:
    """Nearest resistance level above the current price."""
    levels = [l for l in resistance_levels(df) if l > price]
    return min(levels) if levels else None


def nearest_support(df: pd.DataFrame, price: float) -> float | None:
    """Nearest support level below the current price."""
    levels = [l for l in support_levels(df) if l < price]
    return max(levels) if levels else None


# ---------------------------------------------------------------------------
# Breakout detection
# ---------------------------------------------------------------------------

def is_breakout(df: pd.DataFrame, price: float, lookback: int = config.RESISTANCE_LOOKBACK) -> bool:
    """
    True if price has broken above the highest resistance of the lookback window.
    Uses the close of the last `BREAKOUT_CONFIRM` bars to confirm the break.
    """
    tail = df.tail(lookback)
    if tail.empty:
        return False
    # Exclude the most recent bar from the resistance calculation
    reference = tail.iloc[:-config.BREAKOUT_CONFIRM] if len(tail) > config.BREAKOUT_CONFIRM else tail
    if reference.empty:
        return False
    resistance = reference["high"].max()
    # Confirm: last N closes must be above resistance
    last_closes = df["close"].tail(config.BREAKOUT_CONFIRM)
    return bool((last_closes > resistance).all())


# ---------------------------------------------------------------------------
# ATR (Average True Range) — used for dynamic stop sizing
# ---------------------------------------------------------------------------

def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"].shift(1)
    tr = pd.concat([
        (h - l),
        (h - c).abs(),
        (l - c).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(com=period - 1, min_periods=period).mean()


# ---------------------------------------------------------------------------
# Convenience: compute all indicators and return as a dict of latest values
# ---------------------------------------------------------------------------

def compute_all(df: pd.DataFrame) -> dict:
    """Compute all indicators and return the last (most recent) value of each."""
    if df.empty or len(df) < 20:
        return {}

    close = df["close"]

    _vwap    = vwap(df)
    _ema20   = ema(close, config.EMA_PERIOD)
    _sma50   = sma(close, min(config.SMA_PERIOD, len(df)))
    _rsi14   = rsi(close, 14)
    _vol_avg = volume_average(df, 20)
    _rel_vol = relative_volume(df, 20)
    _atr14   = atr(df, 14)

    current_price = close.iloc[-1]

    return {
        "price":       current_price,
        "vwap":        _vwap.iloc[-1],
        "ema20":       _ema20.iloc[-1],
        "sma50":       _sma50.iloc[-1],
        "rsi":         _rsi14.iloc[-1],
        "volume":      df["volume"].iloc[-1],
        "vol_avg":     _vol_avg.iloc[-1],
        "rel_vol":     _rel_vol.iloc[-1],
        "atr":         _atr14.iloc[-1],
        "above_vwap":  current_price > _vwap.iloc[-1],
        "above_ema20": current_price > _ema20.iloc[-1],
        "rsi_in_range": config.RSI_MIN <= _rsi14.iloc[-1] <= config.RSI_MAX,
        "high_rel_vol": _rel_vol.iloc[-1] >= config.REL_VOLUME_MIN,
        "breakout":    is_breakout(df, current_price),
        "resistance":  nearest_resistance(df, current_price),
        "support":     nearest_support(df, current_price),
    }
