"""Unit tests for RiskManager."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
import config

# Patch config values for deterministic tests
config.MAX_RISK_PER_TRADE_PCT  = 0.01
config.MAX_POSITION_PCT        = 0.10
config.MIN_POSITION_SIZE       = 1
config.DAILY_MAX_LOSS_PCT      = 0.03
config.CONSECUTIVE_LOSS_LIMIT  = 3
config.MAX_TRADES_PER_DAY      = 10
config.MIN_RR_RATIO            = 2.0
config.MAX_SPREAD_PCT          = 0.003
config.REL_VOLUME_MIN          = 1.5
config.LOG_DIR                 = "/tmp/ts_test_logs"

from src.risk_manager import RiskManager


EQUITY = 100_000.0


@pytest.fixture
def rm():
    return RiskManager(EQUITY)


# ---------------------------------------------------------------------------
# can_trade
# ---------------------------------------------------------------------------

class TestCanTrade:
    def test_fresh_instance_can_trade(self, rm):
        ok, reason = rm.can_trade()
        assert ok is True
        assert reason == ""

    def test_kill_switch_blocks(self, rm):
        rm.engage_kill_switch()
        ok, reason = rm.can_trade()
        assert ok is False
        assert "KILL" in reason

    def test_disengage_kill_switch(self, rm):
        rm.engage_kill_switch()
        rm.disengage_kill_switch()
        ok, _ = rm.can_trade()
        assert ok is True

    def test_max_trades_per_day_blocks(self, rm):
        for _ in range(config.MAX_TRADES_PER_DAY):
            rm.record_trade_result(10)   # winning trades to avoid consec-loss halt
        ok, reason = rm.can_trade()
        assert ok is False
        assert "max trades" in reason.lower()

    def test_daily_loss_halt(self, rm):
        # Force a loss exceeding 3% of equity
        big_loss = -(EQUITY * config.DAILY_MAX_LOSS_PCT + 1)
        rm.record_trade_result(big_loss)
        ok, reason = rm.can_trade()
        assert ok is False
        assert "daily loss" in reason.lower()

    def test_consecutive_loss_halt(self, rm):
        for _ in range(config.CONSECUTIVE_LOSS_LIMIT):
            rm.record_trade_result(-100)
        ok, reason = rm.can_trade()
        assert ok is False
        assert "consecutive" in reason.lower()

    def test_consecutive_loss_resets_on_win(self, rm):
        for _ in range(config.CONSECUTIVE_LOSS_LIMIT - 1):
            rm.record_trade_result(-100)
        # One win resets the counter
        rm.record_trade_result(500)
        ok, _ = rm.can_trade()
        assert ok is True
        assert rm.state.consecutive_losses == 0


# ---------------------------------------------------------------------------
# daily_reset
# ---------------------------------------------------------------------------

class TestDailyReset:
    def test_reset_clears_state(self, rm):
        rm.record_trade_result(-100)
        rm.record_trade_result(-100)
        rm.daily_reset(EQUITY)
        assert rm.state.daily_realized_pnl   == 0.0
        assert rm.state.trades_today          == 0
        assert rm.state.consecutive_losses    == 0
        assert rm.state.daily_loss_halt       is False
        assert rm.state.consec_loss_halt      is False

    def test_reset_updates_opening_equity(self, rm):
        new_equity = 110_000.0
        rm.daily_reset(new_equity)
        assert rm.opening_equity == new_equity
        assert rm.equity         == new_equity


# ---------------------------------------------------------------------------
# rr_ratio
# ---------------------------------------------------------------------------

class TestRRRatio:
    def test_basic_2to1(self, rm):
        rr = rm.rr_ratio(entry=100, stop=95, target=110)
        assert abs(rr - 2.0) < 1e-6

    def test_zero_risk_returns_zero(self, rm):
        # stop == entry
        rr = rm.rr_ratio(entry=100, stop=100, target=110)
        assert rr == 0.0

    def test_negative_risk_returns_zero(self, rm):
        rr = rm.rr_ratio(entry=100, stop=105, target=110)
        assert rr == 0.0


# ---------------------------------------------------------------------------
# validate_signal
# ---------------------------------------------------------------------------

class TestValidateSignal:
    def test_valid_signal(self, rm):
        ok, msg = rm.validate_signal(
            entry=100, stop=95, target=110,
            spread_pct=0.001, rel_vol=2.0,
        )
        assert ok is True, msg

    def test_rr_too_low(self, rm):
        # target only $1 above entry, risk $5 → R:R = 0.2
        ok, msg = rm.validate_signal(
            entry=100, stop=95, target=101,
            spread_pct=0.001, rel_vol=2.0,
        )
        assert ok is False
        assert "R:R" in msg

    def test_spread_too_wide(self, rm):
        ok, msg = rm.validate_signal(
            entry=100, stop=95, target=110,
            spread_pct=0.01,  rel_vol=2.0,
        )
        assert ok is False
        assert "spread" in msg.lower()

    def test_rel_vol_too_low(self, rm):
        ok, msg = rm.validate_signal(
            entry=100, stop=95, target=110,
            spread_pct=0.001, rel_vol=0.5,
        )
        assert ok is False
        assert "volume" in msg.lower()

    def test_stop_above_entry(self, rm):
        ok, msg = rm.validate_signal(
            entry=100, stop=105, target=110,
            spread_pct=0.001, rel_vol=2.0,
        )
        assert ok is False
        assert "stop" in msg.lower()

    def test_zero_prices_invalid(self, rm):
        ok, msg = rm.validate_signal(
            entry=0, stop=0, target=0,
            spread_pct=0, rel_vol=2.0,
        )
        assert ok is False
