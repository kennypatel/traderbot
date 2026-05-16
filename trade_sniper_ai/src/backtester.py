"""
Backtester — replays historical OHLCV data through the strategy engine.
Produces a summary of trades and equity curve statistics.
No broker connection needed; uses MarketData for historical bars only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import pandas as pd

import config
from src import indicators as ind
from src.risk_manager import RiskManager
from src.strategy import StrategyEngine, TradeSignal
from src.utils import log, fmt_currency, fmt_pct


@dataclass
class BacktestTrade:
    symbol:      str
    entry_date:  str
    entry_price: float
    stop_loss:   float
    target:      float
    qty:         int
    exit_date:   Optional[str] = None
    exit_price:  Optional[float] = None
    pnl:         Optional[float] = None
    exit_reason: str = ""


@dataclass
class BacktestResult:
    initial_capital: float
    final_equity:    float
    trades:          list[BacktestTrade] = field(default_factory=list)

    @property
    def total_return_pct(self) -> float:
        return (self.final_equity - self.initial_capital) / self.initial_capital

    @property
    def winning_trades(self) -> list[BacktestTrade]:
        return [t for t in self.trades if (t.pnl or 0) > 0]

    @property
    def losing_trades(self) -> list[BacktestTrade]:
        return [t for t in self.trades if (t.pnl or 0) <= 0]

    @property
    def win_rate(self) -> float:
        if not self.trades:
            return 0.0
        return len(self.winning_trades) / len(self.trades)

    @property
    def avg_win(self) -> float:
        wins = [t.pnl for t in self.winning_trades if t.pnl]
        return sum(wins) / len(wins) if wins else 0.0

    @property
    def avg_loss(self) -> float:
        losses = [t.pnl for t in self.losing_trades if t.pnl]
        return sum(losses) / len(losses) if losses else 0.0

    @property
    def profit_factor(self) -> float:
        gross_win  = sum(t.pnl for t in self.winning_trades if t.pnl and t.pnl > 0)
        gross_loss = abs(sum(t.pnl for t in self.losing_trades if t.pnl and t.pnl < 0))
        return gross_win / gross_loss if gross_loss > 0 else float("inf")

    @property
    def max_drawdown(self) -> float:
        if not self.trades:
            return 0.0
        equity   = self.initial_capital
        peak     = equity
        max_dd   = 0.0
        for t in self.trades:
            equity += t.pnl or 0
            if equity > peak:
                peak = equity
            dd = (peak - equity) / peak
            if dd > max_dd:
                max_dd = dd
        return max_dd

    def summary(self) -> str:
        lines = [
            "",
            "=" * 55,
            "  BACKTEST RESULTS",
            "=" * 55,
            f"  Period           : {config.BACKTEST_START} → {config.BACKTEST_END}",
            f"  Initial Capital  : {fmt_currency(self.initial_capital)}",
            f"  Final Equity     : {fmt_currency(self.final_equity)}",
            f"  Total Return     : {fmt_pct(self.total_return_pct)}",
            f"  Total Trades     : {len(self.trades)}",
            f"  Win Rate         : {fmt_pct(self.win_rate)}",
            f"  Avg Win          : {fmt_currency(self.avg_win)}",
            f"  Avg Loss         : {fmt_currency(self.avg_loss)}",
            f"  Profit Factor    : {self.profit_factor:.2f}",
            f"  Max Drawdown     : {fmt_pct(self.max_drawdown)}",
            "=" * 55,
            "",
        ]
        return "\n".join(lines)


class Backtester:
    def __init__(self, market_data):
        self._md = market_data

    def run(
        self,
        symbols:         Optional[list[str]] = None,
        start:           str = config.BACKTEST_START,
        end:             str = config.BACKTEST_END,
        initial_capital: float = config.BACKTEST_INITIAL_CAPITAL,
    ) -> BacktestResult:
        symbols = symbols or config.WATCHLIST
        log.info("Backtest starting | %s → %s | symbols=%s", start, end, symbols)

        result = BacktestResult(
            initial_capital=initial_capital,
            final_equity=initial_capital,
        )
        equity = initial_capital

        for symbol in symbols:
            log.info("Backtesting %s ...", symbol)
            df = self._md.get_historical_bars(symbol, start=start, end=end, timeframe="1Day")
            if df.empty or len(df) < 30:
                log.warning("Insufficient data for %s — skipping.", symbol)
                continue

            trades = self._simulate(symbol, df, equity)
            for t in trades:
                equity += t.pnl or 0
                result.trades.append(t)

        result.final_equity = equity

        print(result.summary())
        self._save_trades(result.trades)
        return result

    # ------------------------------------------------------------------
    # Per-symbol simulation
    # ------------------------------------------------------------------

    def _simulate(
        self,
        symbol:  str,
        df:      pd.DataFrame,
        equity:  float,
    ) -> list[BacktestTrade]:
        trades: list[BacktestTrade] = []
        open_trade: Optional[BacktestTrade] = None
        risk_mgr = RiskManager(equity)

        for i in range(30, len(df)):
            window = df.iloc[:i]
            row    = df.iloc[i]
            price  = row["close"]

            # Check if open trade hit target or stop
            if open_trade:
                if row["high"] >= open_trade.target:
                    open_trade.exit_date  = str(df.index[i])
                    open_trade.exit_price = open_trade.target
                    open_trade.pnl        = (open_trade.target - open_trade.entry_price) * open_trade.qty
                    open_trade.exit_reason = "target"
                    risk_mgr.record_trade_result(open_trade.pnl)
                    trades.append(open_trade)
                    open_trade = None
                elif row["low"] <= open_trade.stop_loss:
                    open_trade.exit_date  = str(df.index[i])
                    open_trade.exit_price = open_trade.stop_loss
                    open_trade.pnl        = (open_trade.stop_loss - open_trade.entry_price) * open_trade.qty
                    open_trade.exit_reason = "stop"
                    risk_mgr.record_trade_result(open_trade.pnl)
                    trades.append(open_trade)
                    open_trade = None
                continue  # only one position at a time per symbol

            # Check conditions using simplified indicator set on daily bars
            metrics = self._compute_daily_metrics(window)
            if not metrics:
                continue

            can, _ = risk_mgr.can_trade()
            if not can:
                continue

            if not self._passes_daily_filters(metrics, price):
                continue

            # Build trade levels
            atr_val   = metrics["atr"]
            stop_loss = price - atr_val * 1.0
            target    = price + atr_val * config.MIN_RR_RATIO

            if stop_loss <= 0:
                continue

            qty = risk_mgr.position_size(price, stop_loss)
            if qty < 1:
                continue

            open_trade = BacktestTrade(
                symbol=symbol,
                entry_date=str(df.index[i]),
                entry_price=price,
                stop_loss=stop_loss,
                target=target,
                qty=qty,
            )

        # Force-close any still-open trade at last bar
        if open_trade:
            last_price = df["close"].iloc[-1]
            open_trade.exit_date   = str(df.index[-1])
            open_trade.exit_price  = last_price
            open_trade.pnl         = (last_price - open_trade.entry_price) * open_trade.qty
            open_trade.exit_reason = "end_of_data"
            trades.append(open_trade)

        return trades

    # ------------------------------------------------------------------
    # Simplified daily indicator check for backtester
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_daily_metrics(df: pd.DataFrame) -> dict:
        if len(df) < 21:
            return {}
        close = df["close"]
        _ema20 = ind.ema(close, 20).iloc[-1]
        _rsi   = ind.rsi(close, 14).iloc[-1]
        _atr   = ind.atr(df, 14).iloc[-1]
        _rvol  = ind.relative_volume(df, 20).iloc[-1]
        return {
            "ema20":        _ema20,
            "rsi":          _rsi,
            "atr":          _atr,
            "rel_vol":      _rvol,
            "above_ema20":  close.iloc[-1] > _ema20,
            "rsi_ok":       config.RSI_MIN <= _rsi <= config.RSI_MAX,
            "rvol_ok":      _rvol >= config.REL_VOLUME_MIN,
            "breakout":     ind.is_breakout(df, close.iloc[-1]),
        }

    @staticmethod
    def _passes_daily_filters(metrics: dict, price: float) -> bool:
        return (
            metrics.get("above_ema20")
            and metrics.get("rsi_ok")
            and metrics.get("rvol_ok")
            and metrics.get("breakout")
        )

    # ------------------------------------------------------------------
    # Save backtest trades to CSV
    # ------------------------------------------------------------------

    @staticmethod
    def _save_trades(trades: list[BacktestTrade]) -> None:
        os.makedirs("journals", exist_ok=True)
        path = "journals/backtest_trades.csv"
        rows = []
        for t in trades:
            rows.append({
                "symbol":      t.symbol,
                "entry_date":  t.entry_date,
                "entry_price": t.entry_price,
                "stop_loss":   t.stop_loss,
                "target":      t.target,
                "qty":         t.qty,
                "exit_date":   t.exit_date,
                "exit_price":  t.exit_price,
                "pnl":         t.pnl,
                "exit_reason": t.exit_reason,
            })
        pd.DataFrame(rows).to_csv(path, index=False)
        log.info("Backtest trades saved to %s", path)
