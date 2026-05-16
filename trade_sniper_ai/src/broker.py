"""
Broker interface — wraps the Alpaca REST API.
All direct Alpaca calls are isolated here so other modules never touch the SDK.
"""

from __future__ import annotations

import time
from typing import Optional

import alpaca_trade_api as tradeapi
from alpaca_trade_api.rest import APIError

import config
from src.utils import log


class Broker:
    def __init__(self):
        self._api = tradeapi.REST(
            key_id=config.ALPACA_API_KEY,
            secret_key=config.ALPACA_SECRET_KEY,
            base_url=config.ALPACA_BASE_URL,
            api_version="v2",
        )
        self._verify_connection()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _verify_connection(self) -> None:
        try:
            acct = self._api.get_account()
            mode = "LIVE" if config.LIVE_MODE else "PAPER"
            log.info(
                "Broker connected [%s] | equity=%s | buying_power=%s",
                mode, acct.equity, acct.buying_power,
            )
        except APIError as exc:
            log.error("Broker connection failed: %s", exc)
            raise

    def _retry(self, fn, *args, retries: int = 3, **kwargs):
        """Simple exponential-backoff retry wrapper for API calls."""
        for attempt in range(1, retries + 1):
            try:
                return fn(*args, **kwargs)
            except APIError as exc:
                if attempt == retries:
                    raise
                wait = 2 ** attempt
                log.warning("API error (attempt %d/%d): %s — retrying in %ds", attempt, retries, exc, wait)
                time.sleep(wait)

    # ------------------------------------------------------------------
    # Account
    # ------------------------------------------------------------------

    def get_account(self) -> dict:
        acct = self._retry(self._api.get_account)
        return {
            "equity":        float(acct.equity),
            "cash":          float(acct.cash),
            "buying_power":  float(acct.buying_power),
            "portfolio_value": float(acct.portfolio_value),
            "daytrade_count": int(acct.daytrade_count),
            "pattern_day_trader": acct.pattern_day_trader,
            "trading_blocked": acct.trading_blocked,
            "account_blocked": acct.account_blocked,
        }

    # ------------------------------------------------------------------
    # Positions
    # ------------------------------------------------------------------

    def get_positions(self) -> list[dict]:
        positions = self._retry(self._api.list_positions)
        return [
            {
                "symbol":         p.symbol,
                "qty":            float(p.qty),
                "avg_entry":      float(p.avg_entry_price),
                "current_price":  float(p.current_price),
                "market_value":   float(p.market_value),
                "unrealized_pl":  float(p.unrealized_pl),
                "unrealized_plpc": float(p.unrealized_plpc),
                "side":           p.side,
            }
            for p in positions
        ]

    def get_position(self, symbol: str) -> Optional[dict]:
        try:
            p = self._retry(self._api.get_position, symbol)
            return {
                "symbol":        p.symbol,
                "qty":           float(p.qty),
                "avg_entry":     float(p.avg_entry_price),
                "current_price": float(p.current_price),
                "market_value":  float(p.market_value),
                "unrealized_pl": float(p.unrealized_pl),
                "side":          p.side,
            }
        except APIError:
            return None

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    def place_market_order(
        self,
        symbol: str,
        qty: int,
        side: str,
        client_order_id: Optional[str] = None,
    ) -> dict:
        if config.LIVE_MODE is False and not config.PAPER_MODE:
            raise RuntimeError("Neither LIVE_MODE nor PAPER_MODE is active — refusing to place order.")

        kwargs: dict = dict(
            symbol=symbol,
            qty=qty,
            side=side,
            type="market",
            time_in_force="day",
        )
        if client_order_id:
            kwargs["client_order_id"] = client_order_id

        order = self._retry(self._api.submit_order, **kwargs)
        log.info("Order submitted | %s %s x%s | id=%s", side.upper(), symbol, qty, order.id)
        return self._order_to_dict(order)

    def place_bracket_order(
        self,
        symbol: str,
        qty: int,
        side: str,
        take_profit: float,
        stop_loss: float,
        client_order_id: Optional[str] = None,
    ) -> dict:
        kwargs: dict = dict(
            symbol=symbol,
            qty=qty,
            side=side,
            type="market",
            time_in_force="day",
            order_class="bracket",
            take_profit={"limit_price": round(take_profit, 2)},
            stop_loss={"stop_price": round(stop_loss, 2)},
        )
        if client_order_id:
            kwargs["client_order_id"] = client_order_id

        order = self._retry(self._api.submit_order, **kwargs)
        log.info(
            "Bracket order submitted | %s %s x%s | tp=%.2f sl=%.2f | id=%s",
            side.upper(), symbol, qty, take_profit, stop_loss, order.id,
        )
        return self._order_to_dict(order)

    def cancel_order(self, order_id: str) -> bool:
        try:
            self._retry(self._api.cancel_order, order_id)
            log.info("Order cancelled: %s", order_id)
            return True
        except APIError as exc:
            log.error("Failed to cancel order %s: %s", order_id, exc)
            return False

    def cancel_all_orders(self) -> None:
        self._retry(self._api.cancel_all_orders)
        log.info("All open orders cancelled.")

    def get_orders(self, status: str = "open") -> list[dict]:
        orders = self._retry(self._api.list_orders, status=status)
        return [self._order_to_dict(o) for o in orders]

    def close_position(self, symbol: str) -> Optional[dict]:
        try:
            order = self._retry(self._api.close_position, symbol)
            log.info("Position closed: %s", symbol)
            return self._order_to_dict(order)
        except APIError as exc:
            log.error("Failed to close position %s: %s", symbol, exc)
            return None

    def close_all_positions(self) -> None:
        self._retry(self._api.close_all_positions)
        log.warning("EMERGENCY: All positions closed.")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _order_to_dict(order) -> dict:
        return {
            "id":          order.id,
            "symbol":      order.symbol,
            "qty":         float(order.qty or 0),
            "side":        order.side,
            "type":        order.type,
            "status":      order.status,
            "filled_qty":  float(order.filled_qty or 0),
            "filled_avg_price": float(order.filled_avg_price or 0),
            "submitted_at": str(order.submitted_at),
        }

    def is_tradable(self, symbol: str) -> bool:
        try:
            asset = self._retry(self._api.get_asset, symbol)
            return asset.tradable and asset.status == "active"
        except APIError:
            return False
