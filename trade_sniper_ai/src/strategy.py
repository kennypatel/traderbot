"""
Strategy engine — aggregates indicator signals, regime filter, and news
sentiment into a single TradeSignal (or None when conditions aren't met).

A LONG signal is generated only when ALL of the following confirm:
  1. Price above VWAP
  2. Price above 20 EMA
  3. RSI between RSI_MIN and RSI_MAX
  4. Relative volume >= REL_VOLUME_MIN
  5. Price breaks above recent resistance (breakout confirmed)
  6. Market regime is bullish or neutral
  7. Spread is acceptable
  8. R:R >= MIN_RR_RATIO
  9. News sentiment is not strongly negative
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

import config
from src import indicators as ind
from src.utils import log


@dataclass
class TradeSignal:
    symbol:         str
    direction:      str          # "long" | "short"
    entry:          float
    stop_loss:      float
    target:         float
    position_size:  int
    risk_amount:    float
    reward_amount:  float
    rr_ratio:       float
    setup_reason:   str
    market_regime:  str
    news_sentiment: str
    invalidation:   str
    mode:           str
    indicators:     dict


class MarketRegimeFilter:
    """
    Determines overall market direction from SPY and QQQ.
    Regime is bullish when fast EMA > slow EMA, bearish when below, else neutral.
    """

    def classify(self, regime_bars: dict[str, pd.DataFrame]) -> str:
        votes = []
        for ticker, df in regime_bars.items():
            if df.empty or len(df) < config.REGIME_EMA_SLOW:
                continue
            fast = ind.ema(df["close"], config.REGIME_EMA_FAST).iloc[-1]
            slow = ind.ema(df["close"], config.REGIME_EMA_SLOW).iloc[-1]
            if fast > slow * 1.002:
                votes.append("bullish")
            elif fast < slow * 0.998:
                votes.append("bearish")
            else:
                votes.append("neutral")

        if not votes:
            return "neutral"

        bullish = votes.count("bullish")
        bearish = votes.count("bearish")
        if bullish > bearish:
            return "bullish"
        if bearish > bullish:
            return "bearish"
        return "neutral"


class StrategyEngine:
    def __init__(self, risk_manager):
        self._risk = risk_manager
        self._regime_filter = MarketRegimeFilter()

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def evaluate(
        self,
        symbol:       str,
        intraday_df:  pd.DataFrame,
        daily_df:     pd.DataFrame,
        regime_bars:  dict[str, pd.DataFrame],
        snapshot:     dict,
        sentiment:    dict,
    ) -> Optional[TradeSignal]:
        """
        Evaluate all conditions and return a TradeSignal or None.
        Every rejection is logged so the decision journal is complete.
        """
        ctx = f"[{symbol}]"

        if intraday_df.empty or len(intraday_df) < 20:
            log.debug("%s Skipped — insufficient intraday bars (%d)", ctx, len(intraday_df))
            return None

        # --- Compute indicators ---
        metrics = ind.compute_all(intraday_df)
        if not metrics:
            log.debug("%s Skipped — indicator computation returned empty", ctx)
            return None

        price      = snapshot.get("price", metrics["price"])
        spread_pct = snapshot.get("spread_pct", 0)

        # --- Regime ---
        regime = self._regime_filter.classify(regime_bars)
        if regime not in config.ALLOWED_REGIMES:
            log.debug("%s Skipped — regime=%s not in allowed=%s", ctx, regime, config.ALLOWED_REGIMES)
            return None

        # --- Condition checks (each logs its rejection reason) ---
        checks: list[tuple[bool, str]] = [
            (metrics["above_vwap"],       f"price {price:.2f} not above VWAP {metrics['vwap']:.2f}"),
            (metrics["above_ema20"],      f"price {price:.2f} not above EMA20 {metrics['ema20']:.2f}"),
            (metrics["rsi_in_range"],     f"RSI {metrics['rsi']:.1f} outside [{config.RSI_MIN}, {config.RSI_MAX}]"),
            (metrics["high_rel_vol"],     f"rel_vol {metrics['rel_vol']:.2f} < {config.REL_VOLUME_MIN}"),
            (metrics["breakout"],         "no confirmed breakout above resistance"),
            (spread_pct <= config.MAX_SPREAD_PCT, f"spread {spread_pct*100:.3f}% too wide"),
        ]

        for passed, reason in checks:
            if not passed:
                log.debug("%s No signal — %s", ctx, reason)
                return None

        # --- News sentiment ---
        if sentiment.get("blocked"):
            log.debug(
                "%s Blocked by news sentiment | compound=%.3f",
                ctx, sentiment.get("compound", 0),
            )
            return None

        # --- Build trade levels ---
        entry     = price
        atr_val   = metrics.get("atr", entry * 0.01)
        support   = metrics.get("support")

        # Stop: below nearest support or 1× ATR, whichever is tighter
        if support and (entry - support) < atr_val * 1.5:
            stop_loss = support - atr_val * 0.1   # small buffer below support
        else:
            stop_loss = entry - atr_val * 1.0

        if stop_loss <= 0 or stop_loss >= entry:
            log.debug("%s No signal — invalid stop level %.2f", ctx, stop_loss)
            return None

        # Target: 3× ATR above entry (ensures R:R ≥ MIN_RR_RATIO by default)
        target = entry + atr_val * config.MIN_RR_RATIO * (entry - stop_loss) / atr_val
        # Simplify: target = entry + MIN_RR_RATIO * (entry - stop_loss)
        target = entry + config.MIN_RR_RATIO * (entry - stop_loss)

        # --- Risk checks ---
        ok, validation_msg = self._risk.validate_signal(
            entry=entry,
            stop=stop_loss,
            target=target,
            spread_pct=spread_pct,
            rel_vol=metrics["rel_vol"],
        )
        if not ok:
            log.debug("%s Risk check failed — %s", ctx, validation_msg)
            return None

        qty         = self._risk.position_size(entry, stop_loss)
        risk_amt    = self._risk.dollar_risk(entry, stop_loss, qty)
        reward_amt  = self._risk.dollar_reward(entry, target, qty)
        rr          = self._risk.rr_ratio(entry, stop_loss, target)

        setup_reason = (
            f"Above VWAP({metrics['vwap']:.2f}) + EMA20({metrics['ema20']:.2f}), "
            f"RSI={metrics['rsi']:.1f}, relVol={metrics['rel_vol']:.2f}x, "
            f"breakout confirmed, regime={regime}"
        )
        invalidation = (
            f"Close below {stop_loss:.2f} (support break / 1×ATR stop)"
        )
        mode = (
            "live" if config.LIVE_MODE
            else "manual" if config.MANUAL_APPROVAL
            else "paper"
        )

        signal = TradeSignal(
            symbol=symbol,
            direction="long",
            entry=round(entry, 2),
            stop_loss=round(stop_loss, 2),
            target=round(target, 2),
            position_size=qty,
            risk_amount=round(risk_amt, 2),
            reward_amount=round(reward_amt, 2),
            rr_ratio=round(rr, 2),
            setup_reason=setup_reason,
            market_regime=regime,
            news_sentiment=sentiment.get("label", "neutral"),
            invalidation=invalidation,
            mode=mode,
            indicators=metrics,
        )

        log.info("%s SIGNAL GENERATED | entry=%.2f stop=%.2f target=%.2f qty=%d rr=%.2f",
                 ctx, entry, stop_loss, target, qty, rr)
        return signal
