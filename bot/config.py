"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the TDS Randomizer Discord bot."""

    discord_token: str
    daily_channel_id: int | None
    daily_hour: int
    daily_minute: int
    timezone: str
    cache_ttl_seconds: int
    port: int

    @property
    def tzinfo(self) -> ZoneInfo:
        """Return a validated ZoneInfo instance for the configured timezone."""
        return ZoneInfo(self.timezone)


def _parse_optional_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    return int(value.strip())


def _parse_int(value: str | None, default: int, *, minimum: int | None = None, maximum: int | None = None) -> int:
    raw = default if (value is None or not value.strip()) else int(value.strip())
    if minimum is not None and raw < minimum:
        raise ValueError(f"Value {raw} must be >= {minimum}")
    if maximum is not None and raw > maximum:
        raise ValueError(f"Value {raw} must be <= {maximum}")
    return raw


def load_settings(*, require_token: bool = True) -> Settings:
    """Load and validate application settings from environment / .env file."""
    load_dotenv()

    token = os.getenv("DISCORD_TOKEN", "").strip()
    if require_token and not token:
        raise RuntimeError("DISCORD_TOKEN environment variable is required.")

    timezone = os.getenv("TIMEZONE", "Asia/Ho_Chi_Minh").strip() or "Asia/Ho_Chi_Minh"
    try:
        ZoneInfo(timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid TIMEZONE '{timezone}'. Use an IANA name like 'Asia/Ho_Chi_Minh'.") from exc

    return Settings(
        discord_token=token,
        daily_channel_id=_parse_optional_int(os.getenv("DAILY_CHANNEL_ID")),
        daily_hour=_parse_int(os.getenv("DAILY_HOUR"), 8, minimum=0, maximum=23),
        daily_minute=_parse_int(os.getenv("DAILY_MINUTE"), 0, minimum=0, maximum=59),
        timezone=timezone,
        cache_ttl_seconds=_parse_int(os.getenv("DATA_CACHE_TTL_SECONDS"), 21600, minimum=60),
        port=_parse_int(os.getenv("PORT"), 10000, minimum=1, maximum=65535),
    )
