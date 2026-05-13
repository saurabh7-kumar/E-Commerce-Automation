"""Centralised configuration, loaded from environment / .env file."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    gemini_api_key: str
    gemini_model: str
    log_level: str
    db_path: str
    discovery_ttl_days: int
    bridge_host: str
    bridge_port: int
    page_timeout_ms: int
    item_budget_seconds: int
    max_items: int

    @classmethod
    def from_env(cls) -> "Config":
        return cls(
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-1.5-flash").strip(),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
            db_path=os.getenv("DB_PATH", "bot.db").strip(),
            discovery_ttl_days=int(os.getenv("DISCOVERY_TTL_DAYS", "7")),
            bridge_host=os.getenv("BRIDGE_HOST", "127.0.0.1").strip(),
            bridge_port=int(os.getenv("BRIDGE_PORT", "8765")),
            page_timeout_ms=int(os.getenv("PAGE_TIMEOUT_MS", "20000")),
            item_budget_seconds=int(os.getenv("ITEM_BUDGET_SECONDS", "60")),
            max_items=int(os.getenv("MAX_ITEMS", "5")),
        )


def configure_logging(level: str = "INFO") -> None:
    """Set up stdout + rotating file logging."""
    from logging.handlers import RotatingFileHandler

    root = logging.getLogger()
    if root.handlers:
        return  # already configured
    root.setLevel(level)
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s :: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    root.addHandler(stream)

    fh = RotatingFileHandler(
        "bot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)
