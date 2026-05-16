"""
Trade journal — persists every trade to both CSV and SQLite.
Writes are append-only; the journal is never truncated during a session.
"""

from __future__ import annotations

import csv
import os
import sqlite3
from datetime import datetime
from typing import Optional

import config
from src.utils import log, now_eastern


_COLUMNS = [
    "id", "timestamp", "symbol", "direction", "entry", "stop_loss",
    "target", "position_size", "risk_amount", "reward_amount", "rr_ratio",
    "fill_price", "exit_price", "realized_pnl", "status",
    "setup_reason", "market_regime", "news_sentiment",
    "invalidation", "mode", "order_id", "notes",
]


class TradeJournal:
    def __init__(self):
        os.makedirs(os.path.dirname(config.JOURNAL_CSV),  exist_ok=True)
        os.makedirs(os.path.dirname(config.JOURNAL_DB),   exist_ok=True)
        self._init_csv()
        self._init_db()

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _init_csv(self) -> None:
        if not os.path.exists(config.JOURNAL_CSV):
            with open(config.JOURNAL_CSV, "w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=_COLUMNS)
                writer.writeheader()

    def _init_db(self) -> None:
        with self._db() as conn:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS trades (
                    {", ".join(c + " TEXT" for c in _COLUMNS)}
                )
            """)

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(config.JOURNAL_DB)

    # ------------------------------------------------------------------
    # Log a new trade entry
    # ------------------------------------------------------------------

    def log_entry(
        self,
        signal_dict: dict,
        order_id:    Optional[str] = None,
        fill_price:  Optional[float] = None,
    ) -> str:
        trade_id = f"TS-{now_eastern().strftime('%Y%m%d%H%M%S')}-{signal_dict.get('symbol', 'UNK')}"
        row = {col: "" for col in _COLUMNS}
        row.update({
            "id":             trade_id,
            "timestamp":      now_eastern().isoformat(),
            "symbol":         signal_dict.get("symbol", ""),
            "direction":      signal_dict.get("direction", "long"),
            "entry":          signal_dict.get("entry", ""),
            "stop_loss":      signal_dict.get("stop_loss", ""),
            "target":         signal_dict.get("target", ""),
            "position_size":  signal_dict.get("position_size", ""),
            "risk_amount":    signal_dict.get("risk_amount", ""),
            "reward_amount":  signal_dict.get("reward_amount", ""),
            "rr_ratio":       signal_dict.get("rr_ratio", ""),
            "fill_price":     fill_price or "",
            "setup_reason":   signal_dict.get("setup_reason", ""),
            "market_regime":  signal_dict.get("market_regime", ""),
            "news_sentiment": signal_dict.get("news_sentiment", ""),
            "invalidation":   signal_dict.get("invalidation", ""),
            "mode":           signal_dict.get("mode", "paper"),
            "order_id":       order_id or "",
            "status":         "open",
        })
        self._write_row(row)
        log.debug("Journal entry logged: %s", trade_id)
        return trade_id

    # ------------------------------------------------------------------
    # Update an existing trade (on exit)
    # ------------------------------------------------------------------

    def log_exit(
        self,
        trade_id:    str,
        exit_price:  float,
        realized_pnl: float,
        status:      str = "closed",
        notes:       str = "",
    ) -> None:
        self._update_db(trade_id, {
            "exit_price":    exit_price,
            "realized_pnl":  realized_pnl,
            "status":        status,
            "notes":         notes,
        })
        self._append_exit_csv(trade_id, exit_price, realized_pnl, status, notes)
        log.info("Journal exit logged | id=%s pnl=%.2f status=%s", trade_id, realized_pnl, status)

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def get_today_trades(self) -> list[dict]:
        today = now_eastern().strftime("%Y-%m-%d")
        with self._db() as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT * FROM trades WHERE timestamp LIKE ?",
                (f"{today}%",),
            )
            return [dict(r) for r in cur.fetchall()]

    def get_all_trades(self) -> list[dict]:
        with self._db() as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute("SELECT * FROM trades ORDER BY timestamp DESC")
            return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------
    # Internal writers
    # ------------------------------------------------------------------

    def _write_row(self, row: dict) -> None:
        # CSV
        with open(config.JOURNAL_CSV, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=_COLUMNS)
            writer.writerow(row)
        # SQLite
        with self._db() as conn:
            placeholders = ", ".join("?" for _ in _COLUMNS)
            conn.execute(
                f"INSERT INTO trades VALUES ({placeholders})",
                [str(row.get(c, "")) for c in _COLUMNS],
            )

    def _update_db(self, trade_id: str, updates: dict) -> None:
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values     = list(updates.values()) + [trade_id]
        with self._db() as conn:
            conn.execute(
                f"UPDATE trades SET {set_clause} WHERE id = ?",
                values,
            )

    def _append_exit_csv(
        self,
        trade_id: str,
        exit_price: float,
        pnl: float,
        status: str,
        notes: str,
    ) -> None:
        # Re-read the row from DB and overwrite the matching CSV line
        # (CSV is append-only; we write a supplementary update row)
        row = {col: "" for col in _COLUMNS}
        row.update({
            "id":           trade_id + "-EXIT",
            "timestamp":    now_eastern().isoformat(),
            "exit_price":   exit_price,
            "realized_pnl": pnl,
            "status":       status,
            "notes":        notes,
        })
        with open(config.JOURNAL_CSV, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=_COLUMNS)
            writer.writerow(row)
