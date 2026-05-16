"""
TradeSniper AI — entry point.

Usage:
    python main.py               # Run live trading loop (paper by default)
    python main.py --backtest    # Run backtester and exit
    python main.py --kill        # Engage emergency kill switch and exit
"""

from __future__ import annotations

import argparse
import signal
import sys
import time

import config
from src.broker       import Broker
from src.market_data  import MarketData
from src.news_sentiment import NewsSentiment
from src.strategy     import StrategyEngine
from src.risk_manager import RiskManager
from src.execution    import ExecutionEngine
from src.journal      import TradeJournal
from src.dashboard    import Dashboard
from src.backtester   import Backtester
from src.utils        import log, is_market_open, minutes_since_open


# ---------------------------------------------------------------------------
# Graceful shutdown
# ---------------------------------------------------------------------------

_SHUTDOWN = False

def _handle_sigint(sig, frame):
    global _SHUTDOWN
    log.warning("SIGINT received — initiating graceful shutdown.")
    _SHUTDOWN = True

signal.signal(signal.SIGINT,  _handle_sigint)
signal.signal(signal.SIGTERM, _handle_sigint)


# ---------------------------------------------------------------------------
# Bootstrap validation
# ---------------------------------------------------------------------------

def _validate_config() -> None:
    if config.LIVE_MODE:
        log.critical("=" * 60)
        log.critical("  LIVE MODE IS ENABLED — REAL MONEY WILL BE USED")
        log.critical("=" * 60)
        if not config.ALPACA_API_KEY or not config.ALPACA_SECRET_KEY:
            log.critical("Live API keys not set. Aborting.")
            sys.exit(1)
    else:
        log.info("Running in PAPER mode — no real money at risk.")

    if not config.ALPACA_API_KEY:
        log.error("ALPACA_API_KEY not set. Check your .env file.")
        sys.exit(1)


# ---------------------------------------------------------------------------
# Main trading loop
# ---------------------------------------------------------------------------

def run_trading_loop() -> None:
    _validate_config()

    broker    = Broker()
    md        = MarketData()
    news      = NewsSentiment()
    journal   = TradeJournal()
    dashboard = Dashboard()

    account   = broker.get_account()
    risk_mgr  = RiskManager(initial_equity=account["equity"])
    strategy  = StrategyEngine(risk_mgr)
    executor  = ExecutionEngine(broker)

    log.info("TradeSniper AI started | equity=%s", account["equity"])

    last_day_reset   = ""
    active_signals:  list[dict] = []
    current_regime   = "unknown"

    while not _SHUTDOWN:
        try:
            now_str = _today_str()

            # ---- Daily reset ----
            if now_str != last_day_reset:
                account = broker.get_account()
                risk_mgr.daily_reset(account["equity"])
                last_day_reset = now_str
                log.info("Daily reset complete.")

            # ---- Market hours gate ----
            if not is_market_open():
                log.debug("Market closed — sleeping 60s.")
                _sleep_unless_shutdown(60)
                continue

            # ---- Premarket buffer ----
            if minutes_since_open() < config.PREMARKET_BUFFER_MINUTES:
                log.debug("Within premarket buffer — sleeping 30s.")
                _sleep_unless_shutdown(30)
                continue

            # ---- Risk gate ----
            can_trade, reason = risk_mgr.can_trade()
            if not can_trade:
                log.info("Trading halted: %s", reason)
                _refresh_dashboard(dashboard, broker, risk_mgr, active_signals, current_regime)
                _sleep_unless_shutdown(config.STATUS_INTERVAL_SECONDS)
                continue

            # ---- Regime filter ----
            regime_bars    = md.get_regime_bars()
            from src.strategy import MarketRegimeFilter
            current_regime = MarketRegimeFilter().classify(regime_bars)

            # ---- Scan watchlist ----
            active_signals = []
            for symbol in config.WATCHLIST:
                if _SHUTDOWN:
                    break

                # Skip symbols already held
                if broker.get_position(symbol):
                    log.debug("[%s] Position already open — skipping scan.", symbol)
                    continue

                intraday_df = md.get_intraday_bars(symbol)
                daily_df    = md.get_daily_bars(symbol)
                snapshot    = md.get_snapshot(symbol)

                if intraday_df.empty or snapshot is None:
                    log.debug("[%s] No data available.", symbol)
                    continue

                sentiment = news.analyse(symbol)

                signal = strategy.evaluate(
                    symbol=symbol,
                    intraday_df=intraday_df,
                    daily_df=daily_df,
                    regime_bars=regime_bars,
                    snapshot=snapshot,
                    sentiment=sentiment,
                )

                if signal is None:
                    continue

                # ---- Re-check risk before execution ----
                can, reason = risk_mgr.can_trade()
                if not can:
                    log.info("Risk gate blocked execution for %s: %s", symbol, reason)
                    break

                active_signals.append({
                    "symbol":    signal.symbol,
                    "entry":     signal.entry,
                    "stop_loss": signal.stop_loss,
                    "target":    signal.target,
                    "rr_ratio":  signal.rr_ratio,
                })

                order = executor.execute(signal)
                if order:
                    trade_id = journal.log_entry(
                        signal_dict={
                            "symbol":         signal.symbol,
                            "direction":      signal.direction,
                            "entry":          signal.entry,
                            "stop_loss":      signal.stop_loss,
                            "target":         signal.target,
                            "position_size":  signal.position_size,
                            "risk_amount":    signal.risk_amount,
                            "reward_amount":  signal.reward_amount,
                            "rr_ratio":       signal.rr_ratio,
                            "setup_reason":   signal.setup_reason,
                            "market_regime":  signal.market_regime,
                            "news_sentiment": signal.news_sentiment,
                            "invalidation":   signal.invalidation,
                            "mode":           signal.mode,
                        },
                        order_id=order["id"],
                        fill_price=order.get("filled_avg_price"),
                    )
                    log.info("Trade journalled: %s", trade_id)

            # ---- Dashboard ----
            _refresh_dashboard(dashboard, broker, risk_mgr, active_signals, current_regime)

            # ---- Throttle ----
            _sleep_unless_shutdown(config.STATUS_INTERVAL_SECONDS)

        except KeyboardInterrupt:
            break
        except Exception as exc:
            log.exception("Unhandled error in trading loop: %s", exc)
            _sleep_unless_shutdown(10)

    # ---- Shutdown ----
    log.info("TradeSniper AI shutting down.")


# ---------------------------------------------------------------------------
# Dashboard helper
# ---------------------------------------------------------------------------

def _refresh_dashboard(
    dashboard:      Dashboard,
    broker:         Broker,
    risk_mgr:       RiskManager,
    active_signals: list[dict],
    regime:         str,
) -> None:
    if not dashboard.should_print():
        return
    try:
        account   = broker.get_account()
        positions = broker.get_positions()
        dashboard.print_status(
            account=account,
            positions=positions,
            risk_status=risk_mgr.status(),
            active_signals=active_signals,
            regime=regime,
        )
    except Exception as exc:
        log.warning("Dashboard refresh failed: %s", exc)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _today_str() -> str:
    from src.utils import now_eastern
    return now_eastern().strftime("%Y-%m-%d")


def _sleep_unless_shutdown(seconds: float) -> None:
    deadline = time.time() + seconds
    while not _SHUTDOWN and time.time() < deadline:
        time.sleep(0.25)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="TradeSniper AI")
    parser.add_argument("--backtest", action="store_true", help="Run backtester and exit")
    parser.add_argument("--kill",     action="store_true", help="Engage kill switch via API and exit")
    args = parser.parse_args()

    if args.backtest:
        md = MarketData()
        bt = Backtester(md)
        bt.run()
        return

    if args.kill:
        log.critical("Kill switch requested from CLI.")
        broker   = Broker()
        executor = ExecutionEngine(broker)
        executor.emergency_flatten()
        return

    run_trading_loop()


if __name__ == "__main__":
    main()
