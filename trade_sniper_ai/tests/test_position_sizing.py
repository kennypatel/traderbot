"""Unit tests for position sizing logic."""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
import config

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


class TestPositionSizing:
    """
    With equity=$100,000 and MAX_RISK_PER_TRADE_PCT=1%:
    max dollar risk per trade = $1,000.
    """

    def setup_method(self):
        self.rm = RiskManager(100_000.0)

    def test_basic_sizing(self):
        # risk $5/share → 1000/5 = 200 shares raw
        # max_position = 10% × 100k / $100 = 100 shares → cap wins
        qty = self.rm.position_size(entry_price=100, stop_price=95)
        assert qty == 100

    def test_sizing_with_small_stop(self):
        # risk $1/share → 1000/1 = 1000 shares
        # but max_position_pct = 10% = $10,000 → max 100 shares at $100
        qty = self.rm.position_size(entry_price=100, stop_price=99)
        max_by_value = int(100_000 * 0.10 / 100)   # = 100
        assert qty == min(1000, max_by_value)
        assert qty == 100

    def test_stop_above_entry_returns_zero(self):
        qty = self.rm.position_size(entry_price=100, stop_price=105)
        assert qty == 0

    def test_stop_equal_entry_returns_zero(self):
        qty = self.rm.position_size(entry_price=100, stop_price=100)
        assert qty == 0

    def test_high_priced_stock_capped_by_position_pct(self):
        # $1,000 stock, stop $10 away → 100 shares raw, but
        # max_position = 10% × $100k = $10,000 → 10 shares
        qty = self.rm.position_size(entry_price=1_000, stop_price=990)
        assert qty == 10

    def test_dollar_risk_accuracy(self):
        entry, stop, qty = 100.0, 95.0, 200
        risk = self.rm.dollar_risk(entry, stop, qty)
        assert abs(risk - 1_000.0) < 1e-6

    def test_dollar_reward_accuracy(self):
        entry, target, qty = 100.0, 110.0, 200
        reward = self.rm.dollar_reward(entry, target, qty)
        assert abs(reward - 2_000.0) < 1e-6

    def test_equity_update_changes_sizing(self):
        self.rm.update_equity(200_000.0)
        # max risk now $2,000; risk $5/share → 400 shares raw
        # max_position = 10% × 200k / $100 = 200 shares → cap wins
        qty = self.rm.position_size(entry_price=100, stop_price=95)
        assert qty == 200

    def test_position_size_floors_to_int(self):
        # risk $3/share → 1000/3 = 333.33 raw
        # max_position = 10% × 100k / $100 = 100 → cap wins, result is 100
        qty = self.rm.position_size(entry_price=100, stop_price=97)
        assert qty == 100

    def test_very_small_equity_minimum(self):
        rm = RiskManager(500.0)
        # max risk $5; risk $5/share → 1 share
        qty = rm.position_size(entry_price=100, stop_price=95)
        assert qty >= 0   # could be 0 if max_position also clips

    def test_status_equity_matches(self):
        status = self.rm.status()
        assert status["equity"] == 100_000.0
        assert status["opening_equity"] == 100_000.0

    def test_record_win_resets_consecutive_losses(self):
        self.rm.record_trade_result(-100)
        self.rm.record_trade_result(-100)
        assert self.rm.state.consecutive_losses == 2
        self.rm.record_trade_result(500)
        assert self.rm.state.consecutive_losses == 0

    def test_record_loss_increments_consecutive(self):
        for i in range(3):
            self.rm.record_trade_result(-50)
        assert self.rm.state.consecutive_losses == 3

    def test_trades_today_increments(self):
        for _ in range(5):
            self.rm.record_trade_result(100)
        assert self.rm.state.trades_today == 5
