"""
Risk Manager — position sizing, daily loss limits, kill-switch logic.
This module is the single source of truth for all risk decisions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import config
from src.utils import log, fmt_currency, fmt_pct


@dataclass
class RiskState:
    daily_realized_pnl: float = 0.0
    consecutive_losses: int   = 0
    trades_today:       int   = 0
    kill_switch:        bool  = False
    daily_loss_halt:    bool  = False
    consec_loss_halt:   bool  = False


class RiskManager:
    def __init__(self, initial_equity: float):
        self.equity          = initial_equity
        self.opening_equity  = initial_equity
        self.state           = RiskState()

    # ------------------------------------------------------------------
    # Equity update (call after each fill / account refresh)
    # ------------------------------------------------------------------

    def update_equity(self, new_equity: float) -> None:
        self.equity = new_equity

    # ------------------------------------------------------------------
    # Position sizing
    # ------------------------------------------------------------------

    def position_size(
        self,
        entry_price: float,
        stop_price:  float,
    ) -> int:
        """
        Calculate share count so that risk = MAX_RISK_PER_TRADE_PCT × equity.
        Returns 0 if the parameters are invalid.
        """
        risk_per_share = entry_price - stop_price
        if risk_per_share <= 0:
            log.warning("Invalid stop: entry=%.2f stop=%.2f", entry_price, stop_price)
            return 0

        max_risk_dollars = self.equity * config.MAX_RISK_PER_TRADE_PCT
        raw_shares       = max_risk_dollars / risk_per_share
        shares           = int(raw_shares)  # floor — never round up

        # Clip by max position value
        max_by_value = int((self.equity * config.MAX_POSITION_PCT) / entry_price)
        shares = min(shares, max_by_value)
        shares = max(shares, 0)

        return shares

    def dollar_risk(self, entry: float, stop: float, qty: int) -> float:
        return max(0.0, (entry - stop) * qty)

    def dollar_reward(self, entry: float, target: float, qty: int) -> float:
        return max(0.0, (target - entry) * qty)

    def rr_ratio(self, entry: float, stop: float, target: float) -> float:
        risk   = entry - stop
        reward = target - entry
        if risk <= 0:
            return 0.0
        return reward / risk

    # ------------------------------------------------------------------
    # Pre-trade checks
    # ------------------------------------------------------------------

    def can_trade(self) -> tuple[bool, str]:
        """Return (True, '') if allowed, (False, reason) otherwise."""
        if self.state.kill_switch:
            return False, "KILL SWITCH ACTIVE"

        if self.state.daily_loss_halt:
            return False, (
                f"Daily loss limit reached "
                f"({fmt_pct(config.DAILY_MAX_LOSS_PCT)} of opening equity)"
            )

        if self.state.consec_loss_halt:
            return False, (
                f"Consecutive loss limit reached ({config.CONSECUTIVE_LOSS_LIMIT})"
            )

        if self.state.trades_today >= config.MAX_TRADES_PER_DAY:
            return False, (
                f"Max trades per day reached ({config.MAX_TRADES_PER_DAY})"
            )

        return True, ""

    def validate_signal(
        self,
        entry: float,
        stop:  float,
        target: float,
        spread_pct: float,
        rel_vol: float,
    ) -> tuple[bool, str]:
        """Validate a specific signal's parameters before sizing."""
        if entry <= 0 or stop <= 0 or target <= 0:
            return False, "Invalid price levels"

        if stop >= entry:
            return False, f"Stop ({fmt_currency(stop)}) must be below entry ({fmt_currency(entry)})"

        if target <= entry:
            return False, f"Target ({fmt_currency(target)}) must be above entry ({fmt_currency(entry)})"

        rr = self.rr_ratio(entry, stop, target)
        if rr < config.MIN_RR_RATIO:
            return False, f"R:R {rr:.2f} below minimum {config.MIN_RR_RATIO}"

        if spread_pct > config.MAX_SPREAD_PCT:
            return False, f"Spread {fmt_pct(spread_pct)} too wide (max {fmt_pct(config.MAX_SPREAD_PCT)})"

        if rel_vol < config.REL_VOLUME_MIN:
            return False, f"Relative volume {rel_vol:.2f} below minimum {config.REL_VOLUME_MIN}"

        qty = self.position_size(entry, stop)
        if qty < config.MIN_POSITION_SIZE:
            return False, f"Position size {qty} below minimum {config.MIN_POSITION_SIZE}"

        return True, ""

    # ------------------------------------------------------------------
    # Post-trade updates
    # ------------------------------------------------------------------

    def record_trade_result(self, pnl: float) -> None:
        self.state.trades_today       += 1
        self.state.daily_realized_pnl += pnl

        if pnl < 0:
            self.state.consecutive_losses += 1
        else:
            self.state.consecutive_losses = 0

        self._check_limits()

    def _check_limits(self) -> None:
        daily_loss = self.state.daily_realized_pnl
        loss_limit = -abs(self.opening_equity * config.DAILY_MAX_LOSS_PCT)

        if daily_loss <= loss_limit:
            self.state.daily_loss_halt = True
            log.warning(
                "DAILY LOSS LIMIT HIT | realized=%s limit=%s",
                fmt_currency(daily_loss), fmt_currency(loss_limit),
            )

        if self.state.consecutive_losses >= config.CONSECUTIVE_LOSS_LIMIT:
            self.state.consec_loss_halt = True
            log.warning(
                "CONSECUTIVE LOSS LIMIT HIT | count=%d",
                self.state.consecutive_losses,
            )

    # ------------------------------------------------------------------
    # Kill switch
    # ------------------------------------------------------------------

    def engage_kill_switch(self) -> None:
        self.state.kill_switch = True
        log.critical("EMERGENCY KILL SWITCH ENGAGED — no further trades will be placed.")

    def disengage_kill_switch(self) -> None:
        self.state.kill_switch = False
        log.warning("Kill switch disengaged.")

    # ------------------------------------------------------------------
    # Daily reset (call at start of each session)
    # ------------------------------------------------------------------

    def daily_reset(self, current_equity: float) -> None:
        self.opening_equity             = current_equity
        self.equity                     = current_equity
        self.state.daily_realized_pnl   = 0.0
        self.state.consecutive_losses   = 0
        self.state.trades_today         = 0
        self.state.daily_loss_halt      = False
        self.state.consec_loss_halt     = False
        log.info("Risk state reset | opening_equity=%s", fmt_currency(current_equity))

    # ------------------------------------------------------------------
    # Status summary
    # ------------------------------------------------------------------

    def status(self) -> dict:
        return {
            "equity":             self.equity,
            "opening_equity":     self.opening_equity,
            "daily_pnl":          self.state.daily_realized_pnl,
            "daily_pnl_pct":      self.state.daily_realized_pnl / self.opening_equity if self.opening_equity else 0,
            "trades_today":       self.state.trades_today,
            "consecutive_losses": self.state.consecutive_losses,
            "kill_switch":        self.state.kill_switch,
            "daily_loss_halt":    self.state.daily_loss_halt,
            "consec_loss_halt":   self.state.consec_loss_halt,
            "can_trade":          self.can_trade()[0],
        }
