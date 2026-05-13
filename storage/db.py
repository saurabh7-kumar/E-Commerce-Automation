"""Tiny data-access layer over a single SQLite file.

Wraps the three tables defined in ``schema.sql``: ``config``,
``discovery_cache`` and ``query_log``. All methods are synchronous —
SQLite handles its own locking and the bot is single-user.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SCHEMA_FILE = Path(__file__).parent / "schema.sql"


class Database:
    """Thin wrapper around a single sqlite3 connection."""

    def __init__(self, path: str = "bot.db") -> None:
        self.path = path
        self.conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self._apply_schema()

    def _apply_schema(self) -> None:
        with open(SCHEMA_FILE, "r", encoding="utf-8") as fh:
            self.conn.executescript(fh.read())
        self.conn.commit()

    # ---- config ---------------------------------------------------------

    def get_config(self, key: str) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM config WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else None

    def set_config(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO config(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()

    def set_address(self, address: str, pincode: str) -> None:
        """Atomic rewrite of both address and pincode."""
        with self.conn:
            self.conn.execute(
                "INSERT INTO config(key, value) VALUES ('address', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (address,),
            )
            self.conn.execute(
                "INSERT INTO config(key, value) VALUES ('pincode', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (pincode,),
            )

    def get_address(self) -> tuple[str, str] | None:
        addr = self.get_config("address")
        pin = self.get_config("pincode")
        if addr and pin:
            return addr, pin
        return None

    # ---- discovery cache ------------------------------------------------

    def get_discovery(
        self, item_signature: str, platform: str, ttl_days: int
    ) -> list[str] | None:
        row = self.conn.execute(
            "SELECT urls_json, fetched_at FROM discovery_cache "
            "WHERE item_signature = ? AND platform = ?",
            (item_signature, platform),
        ).fetchone()
        if not row:
            return None
        fetched_at = row["fetched_at"]
        if isinstance(fetched_at, str):
            fetched_at = datetime.fromisoformat(fetched_at)
        if datetime.utcnow() - fetched_at > timedelta(days=ttl_days):
            return None
        try:
            return json.loads(row["urls_json"])
        except json.JSONDecodeError:
            return None

    def set_discovery(
        self, item_signature: str, platform: str, urls: list[str]
    ) -> None:
        self.conn.execute(
            "INSERT INTO discovery_cache(item_signature, platform, urls_json, fetched_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(item_signature, platform) DO UPDATE SET "
            "urls_json=excluded.urls_json, fetched_at=excluded.fetched_at",
            (item_signature, platform, json.dumps(urls), datetime.utcnow()),
        )
        self.conn.commit()

    # ---- query log ------------------------------------------------------

    def log_query(
        self,
        raw_message: str,
        parsed_items: Any | None = None,
        result: Any | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT INTO query_log(ts, raw_message, parsed_items_json, result_json) "
            "VALUES (?, ?, ?, ?)",
            (
                datetime.utcnow(),
                raw_message,
                json.dumps(parsed_items) if parsed_items is not None else None,
                json.dumps(result) if result is not None else None,
            ),
        )
        self.conn.commit()

    def prune_old_logs(self, days: int = 90) -> int:
        cutoff = datetime.utcnow() - timedelta(days=days)
        cur = self.conn.execute(
            "DELETE FROM query_log WHERE ts < ?", (cutoff,)
        )
        self.conn.commit()
        deleted = cur.rowcount
        if deleted:
            log.info("Pruned %d query_log rows older than %d days", deleted, days)
        return deleted

    def close(self) -> None:
        self.conn.close()
