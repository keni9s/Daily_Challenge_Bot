"""Application entry point running the Discord bot and Render HTTP health server."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp
import discord
from aiohttp import web

from bot.config import Settings, load_settings
from bot.discord_bot import TDSBot
from bot.tds_client import TDSRandomizerClient

logger = logging.getLogger(__name__)


def create_health_app(
    state: dict[str, Any] | None = None,
    tds_client: TDSRandomizerClient | None = None,
) -> web.Application:
    """Create a lightweight aiohttp web app for Render health checks."""

    async def handle_health(request: web.Request) -> web.Response:
        bot: TDSBot | None = state.get("bot") if state is not None else None
        dataset = tds_client._dataset if tds_client is not None else None
        payload = {
            "status": "ok",
            "bot_ready": bot.is_ready() if bot is not None else False,
            "cached_towers": len(dataset.towers) if dataset is not None else 0,
            "cached_maps": len(dataset.maps) if dataset is not None else 0,
            "cached_modes": len(dataset.modes) if dataset is not None else 0,
        }
        return web.json_response(payload, status=200)

    app = web.Application()
    app.router.add_get("/", handle_health)
    app.router.add_get("/health", handle_health)
    app.router.add_get("/heath", handle_health)  # Tolerate common Render typo
    return app


async def run_app(settings: Settings) -> None:
    """Start the HTTP health server and Discord bot with 429 backoff retry."""
    tds_client = TDSRandomizerClient(cache_ttl_seconds=settings.cache_ttl_seconds)
    state: dict[str, Any] = {"bot": None}

    app = create_health_app(state=state, tds_client=tds_client)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=settings.port)
    await site.start()
    logger.info("Health server listening on http://0.0.0.0:%d/health", settings.port)

    backoff_seconds = 60
    try:
        while True:
            bot = TDSBot(settings=settings, tds_client=tds_client)
            state["bot"] = bot
            try:
                await bot.start(settings.discord_token)
                break
            except discord.HTTPException as exc:
                if exc.status in (429, 500, 502, 503, 504):
                    logger.warning(
                        "Discord returned HTTP %s; waiting %ds before retrying login.",
                        exc.status,
                        backoff_seconds,
                    )
                    if not bot.is_closed():
                        await bot.close()
                    await asyncio.sleep(backoff_seconds)
                    backoff_seconds = min(backoff_seconds * 2, 600)
                    continue
                raise
            except (aiohttp.ClientError, discord.GatewayNotFound, OSError) as exc:
                logger.warning(
                    "Transient connection error (%s); waiting %ds before retrying login.",
                    exc,
                    backoff_seconds,
                )
                if not bot.is_closed():
                    await bot.close()
                await asyncio.sleep(backoff_seconds)
                backoff_seconds = min(backoff_seconds * 2, 600)
                continue
            finally:
                if not bot.is_closed():
                    await bot.close()
    finally:
        await tds_client.close()
        await runner.cleanup()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    settings = load_settings(require_token=True)
    asyncio.run(run_app(settings))


if __name__ == "__main__":
    main()
