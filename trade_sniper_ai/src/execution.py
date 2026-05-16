"""
Execution engine — converts a TradeSignal into a real (or paper) order.
Handles manual approval mode, pre-order printing, and order dispatch.
"""

from __future__ import annotations

import uuid
from typing import Optional

import config
from src.broker import Broker
from src.strategy import TradeSignal
from src.utils import log, fmt_signal


class ExecutionEngine:
    def __init__(self, broker: Broker):
        self._broker = broker

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def execute(self, signal: TradeSignal) -> Optional[dict]:
        """
        Print signal details, optionally ask for manual approval,
        then submit the bracket order.
        Returns the order dict on success, None on rejection/failure.
        """
        print(fmt_signal(self._signal_to_dict(signal)))

        if config.MANUAL_APPROVAL:
            approved = self._request_approval(signal.symbol)
            if not approved:
                log.info("[%s] Manual approval denied — skipping trade.", signal.symbol)
                return None

        if config.LIVE_MODE:
            log.warning(
                "LIVE MODE — placing real money order for %s x%d",
                signal.symbol, signal.position_size,
            )
        else:
            log.info(
                "PAPER MODE — placing paper order for %s x%d",
                signal.symbol, signal.position_size,
            )

        # Safety guard: never place a live order unless explicitly enabled
        if config.LIVE_MODE is False:
            # Double-check base URL contains 'paper'
            if "paper" not in config.ALPACA_BASE_URL.lower():
                log.error(
                    "Safety abort: LIVE_MODE=False but base URL does not look like paper (%s)",
                    config.ALPACA_BASE_URL,
                )
                return None

        client_id = f"ts_{signal.symbol}_{uuid.uuid4().hex[:8]}"

        try:
            order = self._broker.place_bracket_order(
                symbol=signal.symbol,
                qty=signal.position_size,
                side="buy",
                take_profit=signal.target,
                stop_loss=signal.stop_loss,
                client_order_id=client_id,
            )
            log.info(
                "[%s] Order placed | id=%s status=%s",
                signal.symbol, order["id"], order["status"],
            )
            return order
        except Exception as exc:
            log.error("[%s] Order submission failed: %s", signal.symbol, exc)
            return None

    # ------------------------------------------------------------------
    # Manual approval prompt
    # ------------------------------------------------------------------

    @staticmethod
    def _request_approval(symbol: str) -> bool:
        try:
            response = input(f"  >>> Approve trade for {symbol}? [y/N]: ").strip().lower()
            return response in {"y", "yes"}
        except (EOFError, KeyboardInterrupt):
            return False

    # ------------------------------------------------------------------
    # Emergency actions
    # ------------------------------------------------------------------

    def emergency_flatten(self) -> None:
        """Cancel all orders and close all positions immediately."""
        log.critical("EMERGENCY FLATTEN — cancelling all orders and closing all positions.")
        self._broker.cancel_all_orders()
        self._broker.close_all_positions()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _signal_to_dict(s: TradeSignal) -> dict:
        return {
            "symbol":         s.symbol,
            "direction":      s.direction,
            "entry":          s.entry,
            "stop_loss":      s.stop_loss,
            "target":         s.target,
            "position_size":  s.position_size,
            "risk_amount":    s.risk_amount,
            "reward_amount":  s.reward_amount,
            "rr_ratio":       s.rr_ratio,
            "setup_reason":   s.setup_reason,
            "market_regime":  s.market_regime,
            "news_sentiment": s.news_sentiment,
            "invalidation":   s.invalidation,
            "mode":           s.mode,
        }
