"""
Market data fetcher — bars, quotes, VWAP anchor, and regime snapshot.
All data is returned as plain dicts / lists of dicts so downstream code
has no SDK dependency.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

import pandas as pd
import alpaca_trade_api as tradeapi
from alpaca_trade_api.rest import APIError

import config
from src.utils import log, now_eastern, EASTERN


class MarketData:
    def __init__(self):
        self._api = tradeapi.REST(
            key_id=config.ALPACA_API_KEY,
            secret_key=config.ALPACA_SECRET_KEY,
            base_url=config.ALPACA_BASE_URL,
            api_version="v2",
        )

    # ------------------------------------------------------------------
    # Bars
    # ------------------------------------------------------------------

    def get_intraday_bars(
        self,
        symbol: str,
        timeframe: str = config.INTRADAY_TIMEFRAME,
        limit: int = config.INTRADAY_LIMIT,
    ) -> pd.DataFrame:
        """Return intraday OHLCV DataFrame, newest bar last."""
        try:
            bars = self._api.get_bars(
                symbol,
                timeframe,
                limit=limit,
                adjustment="raw",
            ).df
            if bars.empty:
                log.warning("No intraday bars returned for %s", symbol)
                return pd.DataFrame()
            bars.index = bars.index.tz_convert(EASTERN)
            bars = bars.rename(columns={
                "open": "open", "high": "high",
                "low": "low",  "close": "close",
                "volume": "volume",
            })
            return bars[["open", "high", "low", "close", "volume"]]
        except APIError as exc:
            log.error("get_intraday_bars(%s): %s", symbol, exc)
            return pd.DataFrame()

    def get_daily_bars(
        self,
        symbol: str,
        limit: int = config.DAILY_LIMIT,
    ) -> pd.DataFrame:
        """Return daily OHLCV DataFrame, newest bar last."""
        try:
            end   = now_eastern().date()
            start = end - timedelta(days=limit * 2)  # extra buffer for weekends
            bars = self._api.get_bars(
                symbol,
                "1Day",
                start=str(start),
                end=str(end),
                adjustment="raw",
            ).df
            if bars.empty:
                return pd.DataFrame()
            bars.index = bars.index.tz_convert(EASTERN)
            bars = bars.rename(columns={
                "open": "open", "high": "high",
                "low": "low",  "close": "close",
                "volume": "volume",
            })
            return bars[["open", "high", "low", "close", "volume"]].tail(limit)
        except APIError as exc:
            log.error("get_daily_bars(%s): %s", symbol, exc)
            return pd.DataFrame()

    def get_historical_bars(
        self,
        symbol: str,
        start: str,
        end: str,
        timeframe: str = "1Day",
    ) -> pd.DataFrame:
        """Used by backtester. Returns full date-range OHLCV."""
        try:
            bars = self._api.get_bars(
                symbol,
                timeframe,
                start=start,
                end=end,
                adjustment="split",
            ).df
            if bars.empty:
                return pd.DataFrame()
            bars.index = pd.to_datetime(bars.index, utc=True).tz_convert(EASTERN)
            return bars[["open", "high", "low", "close", "volume"]]
        except APIError as exc:
            log.error("get_historical_bars(%s %s-%s): %s", symbol, start, end, exc)
            return pd.DataFrame()

    # ------------------------------------------------------------------
    # Quote (bid/ask spread)
    # ------------------------------------------------------------------

    def get_latest_quote(self, symbol: str) -> Optional[dict]:
        try:
            q = self._api.get_latest_quote(symbol)
            bid = float(q.bp)
            ask = float(q.ap)
            spread = ask - bid
            mid    = (bid + ask) / 2 if (bid + ask) > 0 else 1
            return {
                "bid":        bid,
                "ask":        ask,
                "spread":     spread,
                "spread_pct": spread / mid,
                "mid":        mid,
            }
        except APIError as exc:
            log.error("get_latest_quote(%s): %s", symbol, exc)
            return None

    def get_latest_trade(self, symbol: str) -> Optional[float]:
        try:
            t = self._api.get_latest_trade(symbol)
            return float(t.p)
        except APIError as exc:
            log.error("get_latest_trade(%s): %s", symbol, exc)
            return None

    # ------------------------------------------------------------------
    # Snapshot (price + quote together in one call)
    # ------------------------------------------------------------------

    def get_snapshot(self, symbol: str) -> Optional[dict]:
        try:
            snap = self._api.get_snapshot(symbol)
            latest_trade = snap.latest_trade
            latest_quote = snap.latest_quote
            daily        = snap.daily_bar
            prev_daily   = snap.prev_daily_bar

            bid = float(latest_quote.bp)
            ask = float(latest_quote.ap)
            mid = (bid + ask) / 2 if (bid + ask) > 0 else float(latest_trade.p)

            return {
                "price":       float(latest_trade.p),
                "bid":         bid,
                "ask":         ask,
                "mid":         mid,
                "spread_pct":  (ask - bid) / mid if mid else 0,
                "day_open":    float(daily.o),
                "day_high":    float(daily.h),
                "day_low":     float(daily.l),
                "day_volume":  float(daily.v),
                "prev_close":  float(prev_daily.c) if prev_daily else None,
                "prev_volume": float(prev_daily.v) if prev_daily else None,
            }
        except APIError as exc:
            log.error("get_snapshot(%s): %s", symbol, exc)
            return None

    # ------------------------------------------------------------------
    # Relative volume helper
    # ------------------------------------------------------------------

    def get_relative_volume(self, symbol: str, daily_bars: pd.DataFrame) -> float:
        """Current day volume / 20-day average volume."""
        snap = self.get_snapshot(symbol)
        if snap is None or daily_bars.empty:
            return 0.0
        avg_vol = daily_bars["volume"].tail(20).mean()
        if avg_vol == 0:
            return 0.0
        return snap["day_volume"] / avg_vol

    # ------------------------------------------------------------------
    # Regime snapshot for SPY / QQQ
    # ------------------------------------------------------------------

    def get_regime_bars(self) -> dict[str, pd.DataFrame]:
        result = {}
        for ticker in config.REGIME_TICKERS:
            df = self.get_daily_bars(ticker, limit=60)
            if not df.empty:
                result[ticker] = df
        return result
