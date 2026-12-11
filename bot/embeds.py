"""Discord Embed builders for TDS Randomizer challenges."""

from __future__ import annotations

from datetime import datetime, timezone

import discord

from bot.tds_client import ChallengeResult, Tower


def _pick_overview_color(result: ChallengeResult) -> discord.Color:
    if result.gamemode:
        mode_name = result.gamemode.name.lower()
        if mode_name == "hardcore":
            return discord.Color.dark_red()
        if result.gamemode.mode_type == "special":
            return discord.Color.purple()
        if mode_name in ("fallen", "frost"):
            return discord.Color.dark_blue()
    if result.gamemap:
        diff = result.gamemap.difficulty.lower()
        if diff == "insane":
            return discord.Color.red()
        if diff == "hard":
            return discord.Color.orange()
    return discord.Color.teal()


def _pick_tower_color(tower: Tower) -> discord.Color:
    if tower.is_golden:
        return discord.Color.gold()
    if tower.is_exclusive:
        return discord.Color.magenta()
    if tower.is_evolved:
        return discord.Color.blue()
    if tower.is_removed:
        return discord.Color.dark_grey()
    return discord.Color.blurple()


def _format_tower_badges(tower: Tower) -> str:
    tags = [f"**{tower.category}**"]
    if tower.is_golden:
        tags.append("⭐ Golden")
    if tower.is_exclusive:
        tags.append("🎟️ Exclusive")
    if tower.is_evolved:
        tags.append("🧬 Evolved")
    if tower.is_removed:
        tags.append("🚫 Removed")
    return " • ".join(tags)


def build_challenge_embeds(
    result: ChallengeResult,
    *,
    is_daily: bool = False,
    requester_name: str | None = None,
) -> list[discord.Embed]:
    """Build 1 overview embed (Map + Gamemode) + up to 5 tower embeds."""
    title = "🎯 TDS Daily Challenge" if is_daily else "🎲 TDS Random Challenge"
    overview = discord.Embed(
        title=title,
        url=result.share_url,
        color=_pick_overview_color(result),
        timestamp=datetime.now(timezone.utc),
    )

    if result.gamemode:
        mode_label = f"**{result.gamemode.name}** (`{result.gamemode.mode_type.title()}`)"
        overview.add_field(name="🎮 Gamemode", value=mode_label, inline=True)
        overview.set_thumbnail(url=result.gamemode.image_url)
    else:
        overview.add_field(name="🎮 Gamemode", value="Unavailable", inline=True)

    if result.gamemap:
        map_label = (
            f"**{result.gamemap.name}**\n"
            f"Difficulty: `{result.gamemap.difficulty}` • Category: `{result.gamemap.category}`"
        )
        overview.add_field(name="🗺️ Map", value=map_label, inline=True)
        overview.set_image(url=result.gamemap.image_url)
    else:
        overview.add_field(name="🗺️ Map", value="No matching map", inline=True)

    if result.towers:
        loadout_lines = "\n".join(f"**{idx}.** {tower.name}" for idx, tower in enumerate(result.towers, start=1))
    else:
        loadout_lines = "No towers match the current filters."
    overview.add_field(name="🗼 Loadout (5 Towers)", value=loadout_lines, inline=False)

    if result.notes:
        overview.add_field(name="⚠️ Notes", value="\n".join(f"• {note}" for note in result.notes), inline=False)

    footer_text = "Source: tools.tds.wiki/misc/randomizer"
    if requester_name:
        footer_text = f"Requested by {requester_name} • {footer_text}"
    overview.set_footer(text=footer_text)

    embeds: list[discord.Embed] = [overview]

    for idx, tower in enumerate(result.towers, start=1):
        tower_embed = discord.Embed(
            title=f"#{idx} • {tower.name}",
            description=_format_tower_badges(tower),
            color=_pick_tower_color(tower),
        )
        tower_embed.set_thumbnail(url=tower.image_url)
        embeds.append(tower_embed)

    return embeds
