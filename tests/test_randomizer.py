"""Unit tests for TDS Randomizer logic, embeds, and health endpoint."""

from __future__ import annotations

import base64
import datetime as dt
import json
import random
import unittest
from urllib.parse import parse_qs, urlparse

from aiohttp.test_utils import AioHTTPTestCase

from bot.config import load_settings
from bot.discord_bot import build_daily_thread_name
from bot.embeds import build_challenge_embeds
from bot.main import create_health_app
from bot.tds_client import (
    GameMap,
    GameMode,
    RandomizerFilters,
    TDSDataset,
    Tower,
    build_share_url,
    filter_maps,
    filter_towers,
    resolve_image_url,
    roll_challenge,
)


def make_sample_dataset() -> TDSDataset:
    towers = [
        Tower("Scout", resolve_image_url("/wiki-images/DefaultScout0.webp"), "Starter"),
        Tower("Sniper", resolve_image_url("/wiki-images/DefaultSniper0.webp"), "Starter"),
        Tower("Minigunner", resolve_image_url("/wiki-images/Minigunner.webp"), "Intermediate"),
        Tower("Accelerator", resolve_image_url("/wiki-images/Accelerator.webp"), "Hardcore"),
        Tower("Commander", resolve_image_url("/wiki-images/Commander.webp"), "Advanced"),
        Tower("Golden Scout", resolve_image_url("/wiki-images/GoldenScout.webp"), "Golden", is_golden=True),
        Tower("Gladiator", resolve_image_url("/wiki-images/Gladiator.webp"), "Exclusive", is_exclusive=True),
        Tower("Evolved Scout", resolve_image_url("/wiki-images/EvolvedScout.webp"), "Evolved", is_evolved=True),
        Tower("Sentry", resolve_image_url("/wiki-images/Sentry.webp"), "Removed", is_removed=True),
    ]
    maps = [
        GameMap("Abandoned City", resolve_image_url("/wiki-images/AbandonedCity.webp"), "Easy", "Regular"),
        GameMap("Abyssal Trench", resolve_image_url("/wiki-images/AbyssalTrench.webp"), "Hard", "Regular"),
        GameMap("Community Garden", resolve_image_url("/wiki-images/CommunityGarden.webp"), "Normal", "Community"),
        GameMap("Wrecked Battlefield", resolve_image_url("/wiki-images/WreckedBattlefield.webp"), "Insane", "Hardcore"),
        GameMap("Pizza Party", resolve_image_url("/wiki-images/PizzaPartyMap.webp"), "Hard", "Special"),
        GameMap("Winter Stronghold", resolve_image_url("/wiki-images/WinterStronghold.webp"), "Normal", "Event"),
    ]
    modes = [
        GameMode("Molten", resolve_image_url("/wiki-images/Molten.webp"), "regular"),
        GameMode("Fallen", resolve_image_url("/wiki-images/Fallen.webp"), "regular"),
        GameMode("Hardcore", resolve_image_url("/wiki-images/Hardcore.webp"), "regular"),
        GameMode("Pizza Party", resolve_image_url("/wiki-images/PizzaParty.webp"), "special"),
    ]
    return TDSDataset(towers=towers, maps=maps, modes=modes, fetched_at=0.0)


class RandomizerLogicTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dataset = make_sample_dataset()

    def test_resolve_image_url(self) -> None:
        self.assertEqual(
            resolve_image_url("/wiki-images/DefaultScout0.webp"),
            "https://tools.tds.wiki/wiki-images/DefaultScout0.webp",
        )
        self.assertEqual(
            resolve_image_url("https://cdn.example.com/a.png"),
            "https://cdn.example.com/a.png",
        )
        self.assertIn("Unavailable.png", resolve_image_url(None))

    def test_filter_towers_exclusions(self) -> None:
        filtered = filter_towers(
            self.dataset.towers,
            RandomizerFilters(
                exclude_golden=True,
                exclude_exclusive=True,
                exclude_evolved=True,
                exclude_removed=True,
            ),
        )
        names = {t.name for t in filtered}
        self.assertEqual(names, {"Scout", "Sniper", "Minigunner", "Accelerator", "Commander"})

    def test_mode_map_compatibility(self) -> None:
        pizza_mode = next(m for m in self.dataset.modes if m.name == "Pizza Party")
        hardcore_mode = next(m for m in self.dataset.modes if m.name == "Hardcore")
        molten_mode = next(m for m in self.dataset.modes if m.name == "Molten")

        self.assertEqual(
            [m.name for m in filter_maps(self.dataset.maps, mode=pizza_mode)],
            ["Pizza Party"],
        )
        self.assertEqual(
            [m.name for m in filter_maps(self.dataset.maps, mode=hardcore_mode)],
            ["Wrecked Battlefield"],
        )
        self.assertEqual(
            sorted(m.name for m in filter_maps(self.dataset.maps, mode=molten_mode)),
            ["Abandoned City", "Abyssal Trench", "Community Garden"],
        )

    def test_roll_challenge_picks_5_unique_towers_and_valid_share_url(self) -> None:
        result = roll_challenge(
            self.dataset,
            RandomizerFilters(exclude_removed=True),
            rng=random.Random(42),
        )
        self.assertIsNotNone(result.gamemode)
        self.assertIsNotNone(result.gamemap)
        self.assertEqual(len(result.towers), 5)
        self.assertEqual(len({t.name for t in result.towers}), 5)
        self.assertTrue(all(not t.is_removed for t in result.towers))

        parsed = urlparse(result.share_url)
        qs = parse_qs(parsed.query)
        self.assertEqual(qs["map"][0], result.gamemap.name)
        self.assertEqual(qs["mode"][0], result.gamemode.name)
        decoded_towers = json.loads(base64.b64decode(qs["towers"][0]).decode("utf-8"))
        self.assertEqual(decoded_towers, [t.name for t in result.towers])

    def test_default_filters_match_screenshot(self) -> None:
        defaults = RandomizerFilters()
        self.assertTrue(defaults.exclude_exclusive)
        self.assertTrue(defaults.exclude_golden)
        self.assertFalse(defaults.exclude_evolved)
        self.assertTrue(defaults.exclude_removed)

        result = roll_challenge(self.dataset, defaults, rng=random.Random(9))
        self.assertEqual(len(result.towers), 5)
        for tower in result.towers:
            self.assertFalse(tower.is_exclusive)
            self.assertFalse(tower.is_golden)
            self.assertFalse(tower.is_removed)

    def test_preselect_towers_and_deduplication(self) -> None:
        result = roll_challenge(
            self.dataset,
            RandomizerFilters(
                preselect_towers=("Scout", "scout", "Commander", "UnknownTower"),
            ),
            rng=random.Random(12),
        )
        self.assertEqual(len(result.towers), 5)
        self.assertEqual(result.towers[0].name, "Scout")
        self.assertEqual(result.towers[1].name, "Commander")
        self.assertEqual(len({t.name for t in result.towers}), 5)
        self.assertTrue(any("UnknownTower" in note for note in result.notes))

    def test_roll_event_category_falls_back_gracefully(self) -> None:
        result = roll_challenge(
            self.dataset,
            RandomizerFilters(map_categories=("Event",)),
            rng=random.Random(7),
        )
        self.assertIsNotNone(result.gamemap)
        self.assertEqual(result.gamemap.name, "Winter Stronghold")
        self.assertEqual(len(result.towers), 5)

    def test_build_challenge_embeds_structure(self) -> None:
        result = roll_challenge(self.dataset, rng=random.Random(1))
        embeds = build_challenge_embeds(result, is_daily=True)
        self.assertEqual(len(embeds), 6)

        overview = embeds[0]
        self.assertEqual(overview.title, "🎯 TDS Daily Challenge")
        self.assertEqual(overview.url, result.share_url)
        self.assertEqual(overview.image.url, result.gamemap.image_url)
        self.assertEqual(overview.thumbnail.url, result.gamemode.image_url)

        for idx, tower_embed in enumerate(embeds[1:], start=1):
            expected_tower = result.towers[idx - 1]
            self.assertIn(expected_tower.name, tower_embed.title)
            self.assertEqual(tower_embed.thumbnail.url, expected_tower.image_url)
            self.assertIsNone(tower_embed.url)

    def test_build_share_url_empty(self) -> None:
        self.assertEqual(build_share_url(None, None, ()), "https://tools.tds.wiki/misc/randomizer/")

    def test_load_settings_without_token(self) -> None:
        settings = load_settings(require_token=False)
        self.assertGreaterEqual(settings.port, 1)
        self.assertEqual(settings.daily_hour, 7)
        self.assertEqual(settings.daily_minute, 0)
        self.assertEqual(settings.timezone, "UTC")
        self.assertEqual(settings.tzinfo.key, settings.timezone)

    def test_build_daily_thread_name_and_truncation(self) -> None:
        result = roll_challenge(self.dataset, rng=random.Random(3))
        name = build_daily_thread_name(result, dt.datetime(2026, 12, 11, 7, 0, tzinfo=dt.timezone.utc))
        self.assertTrue(name.startswith("Daily Challenge • Dec 11"))
        self.assertLessEqual(len(name), 100)

        long_map = GameMap("A" * 120, "https://tools.tds.wiki/wiki-images/test.webp", "Hard", "Regular")
        long_result = roll_challenge(
            TDSDataset(towers=self.dataset.towers, maps=[long_map], modes=self.dataset.modes, fetched_at=0.0),
            RandomizerFilters(preselect_map=long_map.name),
            rng=random.Random(3),
        )
        truncated = build_daily_thread_name(long_result, dt.datetime(2026, 12, 11, 7, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(len(truncated), 100)
        self.assertTrue(truncated.endswith("..."))


class HealthServerTests(AioHTTPTestCase):
    async def get_application(self):
        return create_health_app()

    async def test_health_endpoint(self) -> None:
        resp = await self.client.request("GET", "/health")
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertIn("bot_ready", data)

    async def test_root_endpoint(self) -> None:
        resp = await self.client.request("GET", "/")
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["status"], "ok")


if __name__ == "__main__":
    unittest.main()
