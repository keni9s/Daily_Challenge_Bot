"""Discord bot with /random slash command, /towers list, and Daily Challenge scheduler."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections import defaultdict

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.config import Settings
from bot.embeds import build_challenge_embeds
from bot.tds_client import (
    ALL_DIFFICULTIES,
    ALL_MAP_CATEGORIES,
    DEFAULT_MAP_CATEGORIES,
    ChallengeResult,
    RandomizerFilters,
    TDSDataset,
    TDSRandomizerClient,
)

logger = logging.getLogger(__name__)

MAP_CATEGORY_CHOICES = [
    app_commands.Choice(name="Default (Regular / Community / Hardcore / Special)", value="default"),
    app_commands.Choice(name="Regular", value="Regular"),
    app_commands.Choice(name="Community", value="Community"),
    app_commands.Choice(name="Hardcore", value="Hardcore"),
    app_commands.Choice(name="Special", value="Special"),
    app_commands.Choice(name="Event", value="Event"),
    app_commands.Choice(name="Story", value="Story"),
    app_commands.Choice(name="PVP", value="PVP"),
    app_commands.Choice(name="Sandbox", value="Sandbox"),
    app_commands.Choice(name="All (including Unplayable)", value="all"),
]

DIFFICULTY_CHOICES = [
    app_commands.Choice(name="Any Difficulty", value="all"),
    app_commands.Choice(name="Very Easy", value="VeryEasy"),
    app_commands.Choice(name="Easy", value="Easy"),
    app_commands.Choice(name="Normal", value="Normal"),
    app_commands.Choice(name="Hard", value="Hard"),
    app_commands.Choice(name="Insane", value="Insane"),
]


def build_daily_thread_name(result: ChallengeResult, now: dt.datetime | None = None) -> str:
    """Format a concise Discord thread title (<= 100 chars) for a daily challenge."""
    current = now or dt.datetime.now(dt.timezone.utc)
    date_label = current.strftime("%b %d")
    mode_name = result.gamemode.name if result.gamemode else "Random"
    map_name = result.gamemap.name if result.gamemap else "Map"
    title = f"Daily Challenge • {date_label} ({mode_name} | {map_name})"
    if len(title) <= 100:
        return title
    return f"{title[:97]}..."


class TDSBot(commands.Bot):
    """Discord Bot serving TDS Randomizer commands and daily challenges."""

    def __init__(self, settings: Settings, tds_client: TDSRandomizerClient) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix=commands.when_mentioned, intents=intents)
        self.settings = settings
        self.tds_client = tds_client

        schedule_time = dt.time(
            hour=settings.daily_hour,
            minute=settings.daily_minute,
            tzinfo=settings.tzinfo,
        )
        self.daily_challenge_task = tasks.loop(time=schedule_time)(self._run_daily_challenge)
        self.daily_challenge_task.before_loop(self._before_daily_challenge)

        self._register_commands()
        self.tree.on_error = self._on_app_command_error

    async def setup_hook(self) -> None:
        try:
            await self.tds_client.get_dataset()
        except Exception:
            logger.warning("Initial TDS dataset warm-up failed; will retry on first request.", exc_info=True)

        synced = await self.tree.sync()
        logger.info("Synced %d application command(s).", len(synced))

        if self.settings.daily_channel_id is not None and not self.daily_challenge_task.is_running():
            self.daily_challenge_task.start()
            logger.info(
                "Scheduled daily challenge for %02d:%02d (%s) in channel %d.",
                self.settings.daily_hour,
                self.settings.daily_minute,
                self.settings.timezone,
                self.settings.daily_channel_id,
            )
        elif self.settings.daily_channel_id is None:
            logger.info("DAILY_CHANNEL_ID is not configured; automatic daily posting is disabled.")

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (ID: %s)", self.user, self.user.id if self.user else "unknown")

    async def close(self) -> None:
        if self.daily_challenge_task.is_running():
            self.daily_challenge_task.cancel()
        await self.tds_client.close()
        await super().close()

    async def _before_daily_challenge(self) -> None:
        await self.wait_until_ready()

    async def _run_daily_challenge(self) -> None:
        channel_id = self.settings.daily_channel_id
        if channel_id is None:
            return
        try:
            await self.post_daily_challenge(channel_id)
        except Exception:
            logger.exception("Failed to send scheduled daily challenge to channel %s.", channel_id)

    async def _on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        logger.exception("Unhandled slash command error: %s", error)
        msg = "❌ Something went wrong while running this command. Please try again."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    async def _get_dataset_fast(self) -> TDSDataset | None:
        """Return cached dataset immediately, or fetch with a short timeout for autocomplete."""
        if self.tds_client._dataset is not None:
            return self.tds_client._dataset
        try:
            return await asyncio.wait_for(self.tds_client.get_dataset(), timeout=2.0)
        except Exception:
            return None

    async def post_daily_challenge(self, channel_id: int) -> discord.Message:
        """Roll a fresh challenge and send it to the target Discord channel."""
        channel = self.get_channel(channel_id)
        if channel is None:
            channel = await self.fetch_channel(channel_id)

        if not isinstance(channel, discord.abc.Messageable):
            raise RuntimeError(f"Channel {channel_id} is not messageable.")

        result = await self.tds_client.roll(RandomizerFilters())
        embeds = build_challenge_embeds(result, is_daily=True)
        message = await channel.send(
            content="🌟 **Today's Daily TDS Challenge is ready!**",
            embeds=embeds,
        )

        if not isinstance(channel, discord.Thread):
            thread_name = build_daily_thread_name(result, dt.datetime.now(self.settings.tzinfo))
            try:
                thread = await message.create_thread(name=thread_name, auto_archive_duration=1440)
                await thread.send("Drop your win screenshot here!")
            except discord.HTTPException as exc:
                logger.warning("Could not create or post in daily challenge thread: %s", exc)

        return message

    def _register_commands(self) -> None:
        @self.tree.command(
            name="random",
            description="Randomize 5 Towers, a Map, and a Gamemode from tools.tds.wiki",
        )
        @app_commands.describe(
            mode="Pin a specific Gamemode (leave empty for random)",
            map_name="Pin a specific Map (leave empty for random)",
            map_category="Map category pool to roll from",
            map_difficulty="Map difficulty filter",
            tower_1="Pre-select Tower #1 (leave empty for random)",
            tower_2="Pre-select Tower #2 (leave empty for random)",
            tower_3="Pre-select Tower #3 (leave empty for random)",
            tower_4="Pre-select Tower #4 (leave empty for random)",
            tower_5="Pre-select Tower #5 (leave empty for random)",
            exclude_exclusive="Exclude Exclusive/Event towers (default: True)",
            exclude_golden="Exclude Golden towers (default: True)",
            exclude_evolved="Exclude Evolved towers (default: False)",
            exclude_removed="Exclude Removed/Unavailable towers (default: True)",
        )
        @app_commands.choices(map_category=MAP_CATEGORY_CHOICES, map_difficulty=DIFFICULTY_CHOICES)
        async def random_command(
            interaction: discord.Interaction,
            mode: str | None = None,
            map_name: str | None = None,
            map_category: str = "default",
            map_difficulty: str = "all",
            tower_1: str | None = None,
            tower_2: str | None = None,
            tower_3: str | None = None,
            tower_4: str | None = None,
            tower_5: str | None = None,
            exclude_exclusive: bool = True,
            exclude_golden: bool = True,
            exclude_evolved: bool = False,
            exclude_removed: bool = True,
        ) -> None:
            await interaction.response.defer(thinking=True)

            if map_category == "default":
                categories = DEFAULT_MAP_CATEGORIES
            elif map_category == "all":
                categories = ALL_MAP_CATEGORIES
            else:
                categories = (map_category,)

            difficulties = ALL_DIFFICULTIES if map_difficulty == "all" else (map_difficulty,)
            preselect_towers = tuple(
                t.strip() for t in (tower_1, tower_2, tower_3, tower_4, tower_5) if t and t.strip()
            )

            filters = RandomizerFilters(
                map_categories=categories,
                map_difficulties=difficulties,
                exclude_golden=exclude_golden,
                exclude_exclusive=exclude_exclusive,
                exclude_evolved=exclude_evolved,
                exclude_removed=exclude_removed,
                preselect_mode=mode,
                preselect_map=map_name,
                preselect_towers=preselect_towers,
            )

            try:
                result = await self.tds_client.roll(filters)
            except Exception as exc:
                logger.exception("Error while rolling challenge from tools.tds.wiki")
                await interaction.followup.send(
                    f"❌ Failed to fetch data from `tools.tds.wiki`: `{exc}`",
                    ephemeral=True,
                )
                return

            embeds = build_challenge_embeds(
                result,
                is_daily=False,
                requester_name=interaction.user.display_name,
            )
            await interaction.followup.send(embeds=embeds)

        @random_command.autocomplete("mode")
        async def mode_autocomplete(
            interaction: discord.Interaction,
            current: str,
        ) -> list[app_commands.Choice[str]]:
            dataset = await self._get_dataset_fast()
            if dataset is None:
                return []
            needle = current.strip().lower()
            matches = [m.name for m in dataset.modes if needle in m.name.lower()]
            return [app_commands.Choice(name=name, value=name) for name in matches[:25]]

        @random_command.autocomplete("map_name")
        async def map_autocomplete(
            interaction: discord.Interaction,
            current: str,
        ) -> list[app_commands.Choice[str]]:
            dataset = await self._get_dataset_fast()
            if dataset is None:
                return []
            needle = current.strip().lower()
            seen: set[str] = set()
            choices: list[app_commands.Choice[str]] = []
            for item in dataset.maps:
                if item.name in seen:
                    continue
                if needle in item.name.lower():
                    seen.add(item.name)
                    choices.append(app_commands.Choice(name=item.name, value=item.name))
                if len(choices) >= 25:
                    break
            return choices

        async def tower_autocomplete(
            interaction: discord.Interaction,
            current: str,
        ) -> list[app_commands.Choice[str]]:
            dataset = await self._get_dataset_fast()
            if dataset is None:
                return []

            ns = interaction.namespace
            already_picked = {
                str(getattr(ns, slot, "") or "").strip().lower()
                for slot in ("tower_1", "tower_2", "tower_3", "tower_4", "tower_5")
            }
            already_picked.discard("")

            needle = current.strip().lower()
            choices: list[app_commands.Choice[str]] = []
            for tower in dataset.towers:
                if tower.name.lower() in already_picked:
                    continue
                if needle in tower.name.lower() or needle in tower.category.lower():
                    label = f"{tower.name} ({tower.category})"
                    choices.append(app_commands.Choice(name=label[:100], value=tower.name))
                if len(choices) >= 25:
                    break
            return choices

        for slot_name in ("tower_1", "tower_2", "tower_3", "tower_4", "tower_5"):
            random_command.autocomplete(slot_name)(tower_autocomplete)

        @self.tree.command(
            name="towers",
            description="View the full list of all TDS towers from tools.tds.wiki",
        )
        async def towers_command(interaction: discord.Interaction) -> None:
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                dataset = await self.tds_client.get_dataset()
            except Exception as exc:
                await interaction.followup.send(f"❌ Failed to fetch towers: `{exc}`", ephemeral=True)
                return

            grouped: dict[str, list[str]] = defaultdict(list)
            for tower in dataset.towers:
                grouped[tower.category].append(tower.name)

            embed = discord.Embed(
                title=f"🗼 All TDS Towers ({len(dataset.towers)})",
                description="Use any tower name below in `/random` (`tower_1` – `tower_5`) to pre-select it.",
                color=discord.Color.blurple(),
            )
            for category, names in grouped.items():
                value = ", ".join(names)
                if len(value) > 1024:
                    value = f"{value[:1020]}..."
                embed.add_field(name=f"{category} ({len(names)})", value=value, inline=False)

            embed.set_footer(text="Source: tools.tds.wiki/misc/randomizer")
            await interaction.followup.send(embed=embed, ephemeral=True)

        @self.tree.command(
            name="daily-now",
            description="Post a Daily Challenge immediately to the configured (or specified) channel",
        )
        @app_commands.describe(channel="Target channel (leave empty to use DAILY_CHANNEL_ID)")
        @app_commands.default_permissions(manage_channels=True)
        async def daily_now_command(
            interaction: discord.Interaction,
            channel: discord.TextChannel | None = None,
        ) -> None:
            target_id = channel.id if channel else (self.settings.daily_channel_id or interaction.channel_id)
            if target_id is None:
                await interaction.response.send_message(
                    "❌ Could not determine a target channel for the Daily Challenge.",
                    ephemeral=True,
                )
                return

            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                await self.post_daily_challenge(target_id)
            except Exception as exc:
                logger.exception("Failed /daily-now command")
                await interaction.followup.send(f"❌ Failed to send Daily Challenge: `{exc}`", ephemeral=True)
                return

            await interaction.followup.send(
                f"✅ Daily Challenge posted to <#{target_id}>!",
                ephemeral=True,
            )

        @self.tree.command(
            name="refresh-data",
            description="Refresh cached Tower, Map, and Gamemode data from tools.tds.wiki",
        )
        @app_commands.default_permissions(manage_guild=True)
        async def refresh_data_command(interaction: discord.Interaction) -> None:
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                dataset = await self.tds_client.get_dataset(force_refresh=True)
            except Exception as exc:
                logger.exception("Failed /refresh-data command")
                await interaction.followup.send(f"❌ Failed to refresh data: `{exc}`", ephemeral=True)
                return

            await interaction.followup.send(
                f"✅ Refreshed data from `tools.tds.wiki`: "
                f"**{len(dataset.towers)}** towers, **{len(dataset.maps)}** maps, **{len(dataset.modes)}** modes.",
                ephemeral=True,
            )
