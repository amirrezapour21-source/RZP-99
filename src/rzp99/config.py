"""Environment configuration with no hard-coded credentials."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Settings:
    app_env: str
    log_level: str
    exchange_api_key: str | None
    exchange_api_secret: str | None
    telegram_bot_token: str | None
    telegram_chat_id: str | None


def load_settings() -> Settings:
    """Load settings from environment variables; secrets are optional."""
    return Settings(
        app_env=os.getenv("APP_ENV", "development").strip(),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        exchange_api_key=os.getenv("EXCHANGE_API_KEY") or None,
        exchange_api_secret=os.getenv("EXCHANGE_API_SECRET") or None,
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN") or None,
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID") or None,
    )
