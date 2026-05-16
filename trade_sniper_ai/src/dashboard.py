"""
Dashboard — prints a live status panel to stdout every STATUS_INTERVAL_SECONDS.
Runs in the main thread via a simple timed loop; no threads required.
"""

from __future__ import annotations

import time
from typing import Optional

import config
from src.utils import log, fmt_currency, fmt_pct, now_eastern


_SEP  = "─" * 65
_BOLD = "\033[1m"
_GRN  = "\033[92m"
_RED  = "\033[91m"
_YLW  = "\033[93m"
_RST  = "\033[0m"


def _color(value: float, positive_good: bool = True) -> str:
    if value > 0:
        return _GRN if positive_good else _RED
    if value < 0:
        return _RED if positive_good else _GRN
    return ""


class Dashboard:
    def __init__(self):
        self._last_print = 0.0

    def should_print(self) -> bool:
        return time.time() - self._last_print >= config.STATUS_INTERVAL_SECONDS

    def print_status(
        self,
        account:    dict,
        positions:  list[dict],
        risk_status: dict,
        active_signals: list[dict],
        regime:     str = "unknown",
    ) -> None:
        self._last_print = time.time()
        lines = self._build(account, positions, risk_status, active_signals, regime)
        print("\n".join(lines), flush=True)

    # ------------------------------------------------------------------
    # Builder
    # ------------------------------------------------------------------

    def _build(
        self,
        account:         dict,
        positions:       list[dict],
        risk_status:     dict,
        active_signals:  list[dict],
        regime:          str,
    ) -> list[str]:
        now   = now_eastern().strftime("%Y-%m-%d %H:%M:%S ET")
        mode  = f"{_BOLD}{'LIVE' if config.LIVE_MODE else 'PAPER'}{_RST}"
        manual = " | MANUAL APPROVAL" if config.MANUAL_APPROVAL else ""

        equity  = account.get("equity", 0)
        cash    = account.get("cash", 0)
        bp      = account.get("buying_power", 0)
        d_pnl   = risk_status.get("daily_pnl", 0)
        d_pct   = risk_status.get("daily_pnl_pct", 0)

        # Unrealized P&L from open positions
        unreal = sum(p.get("unrealized_pl", 0) for p in positions)

        can_trade   = risk_status.get("can_trade", True)
        kill_switch = risk_status.get("kill_switch", False)

        lines = [
            "",
            _SEP,
            f"  {_BOLD}TradeSniper AI{_RST} | {now} | Mode: {mode}{manual}",
            _SEP,
            f"  {'Equity':20s}: {fmt_currency(equity):>12s}   {'Cash':15s}: {fmt_currency(cash)}",
            f"  {'Buying Power':20s}: {fmt_currency(bp):>12s}   {'Unrealized P&L':15s}: "
            f"{_color(unreal)}{fmt_currency(unreal)}{_RST}",
            f"  {'Daily Realized P&L':20s}: "
            f"{_color(d_pnl)}{fmt_currency(d_pnl)} ({fmt_pct(d_pct)}){_RST}",
            _SEP,
        ]

        # Risk status
        status_color = _GRN if can_trade else _RED
        kill_str     = f"  {_RED}⚠  KILL SWITCH ACTIVE{_RST}" if kill_switch else ""
        halt_reasons = []
        if risk_status.get("daily_loss_halt"):
            halt_reasons.append("daily loss limit")
        if risk_status.get("consec_loss_halt"):
            halt_reasons.append(f"{risk_status.get('consecutive_losses')} consecutive losses")
        halt_str = f" [{', '.join(halt_reasons)}]" if halt_reasons else ""

        lines += [
            f"  {'Trades Today':20s}: {risk_status.get('trades_today', 0):>4d} / {config.MAX_TRADES_PER_DAY}",
            f"  {'Consec Losses':20s}: {risk_status.get('consecutive_losses', 0):>4d} / {config.CONSECUTIVE_LOSS_LIMIT}",
            f"  {'Market Regime':20s}: {regime}",
            f"  {'Trading Status':20s}: {status_color}{'✓ ACTIVE' if can_trade else '✗ HALTED' + halt_str}{_RST}",
        ]
        if kill_str:
            lines.append(kill_str)

        lines.append(_SEP)

        # Open positions
        if positions:
            lines.append(f"  {'OPEN POSITIONS':}")
            lines.append(f"  {'Symbol':8s} {'Qty':>6s} {'Avg Entry':>10s} {'Price':>10s} {'Unreal P&L':>12s}")
            for p in positions:
                c = _color(p.get("unrealized_pl", 0))
                lines.append(
                    f"  {p['symbol']:8s} {p['qty']:>6.0f} "
                    f"{fmt_currency(p['avg_entry']):>10s} "
                    f"{fmt_currency(p['current_price']):>10s} "
                    f"{c}{fmt_currency(p['unrealized_pl']):>12s}{_RST}"
                )
        else:
            lines.append("  No open positions.")

        lines.append(_SEP)

        # Active signals
        if active_signals:
            lines.append(f"  ACTIVE SIGNALS ({len(active_signals)})")
            for s in active_signals:
                lines.append(
                    f"  {s.get('symbol'):6s} | entry={fmt_currency(s.get('entry', 0))} "
                    f"stop={fmt_currency(s.get('stop_loss', 0))} "
                    f"target={fmt_currency(s.get('target', 0))} "
                    f"R:R={s.get('rr_ratio', 0):.2f}"
                )
        else:
            lines.append("  No active signals.")

        lines.append(_SEP)
        lines.append("")
        return lines
