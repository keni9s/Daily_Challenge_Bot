"""Async client and randomization engine mirroring https://tools.tds.wiki/misc/randomizer/."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Iterable, Sequence
from urllib.parse import urlencode

import aiohttp

logger = logging.getLogger(__name__)

BASE_URL = "https://tools.tds.wiki"
RANDOMIZER_PAGE_URL = f"{BASE_URL}/misc/randomizer/"
RANDOMIZER_DATA_URL = f"{BASE_URL}/randomizer-data.json"
MODES_DATA_URL = f"{BASE_URL}/modes.json"
UNAVAILABLE_IMAGE_URL = f"{BASE_URL}/htmlassets/Unavailable.png"

REGULAR_MAP_CATEGORIES: tuple[str, ...] = ("Regular", "Community")
DEFAULT_MAP_CATEGORIES: tuple[str, ...] = ("Regular", "Community", "Hardcore", "Special")
ALL_MAP_CATEGORIES: tuple[str, ...] = (
    "Regular",
    "Community",
    "Hardcore",
    "Special",
    "Event",
    "Story",
    "PVP",
    "Sandbox",
    "Removed",
    "Unreleased",
    "Unavailable",
    "Other",
)
ALL_DIFFICULTIES: tuple[str, ...] = ("VeryEasy", "Easy", "Normal", "Hard", "Insane")


@dataclass(frozen=True)
class Tower:
    name: str
    image_url: str
    category: str = "Unknown"
    is_golden: bool = False
    is_exclusive: bool = False
    is_removed: bool = False
    is_evolved: bool = False


@dataclass(frozen=True)
class GameMap:
    name: str
    image_url: str
    difficulty: str = "Unknown"
    category: str = "Unknown"


@dataclass(frozen=True)
class GameMode:
    name: str
    image_url: str
    mode_type: str = "regular"


@dataclass(frozen=True)
class RandomizerFilters:
    map_categories: tuple[str, ...] = DEFAULT_MAP_CATEGORIES
    map_difficulties: tuple[str, ...] = ALL_DIFFICULTIES
    exclude_golden: bool = True
    exclude_exclusive: bool = True
    exclude_evolved: bool = False
    exclude_removed: bool = True
    preselect_mode: str | None = None
    preselect_map: str | None = None
    preselect_towers: tuple[str, ...] = ()
    loadout_size: int = 5


@dataclass(frozen=True)
class ChallengeResult:
    gamemode: GameMode | None
    gamemap: GameMap | None
    towers: tuple[Tower, ...]
    share_url: str
    notes: tuple[str, ...] = field(default_factory=tuple)


@dataclass
class TDSDataset:
    towers: list[Tower]
    maps: list[GameMap]
    modes: list[GameMode]
    fetched_at: float


def resolve_image_url(raw_url: str | None) -> str:
    """Resolve a relative or absolute TDS Tools image URL."""
    if not raw_url:
        return UNAVAILABLE_IMAGE_URL
    cleaned = raw_url.strip()
    if not cleaned:
        return UNAVAILABLE_IMAGE_URL
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    if not cleaned.startswith("/"):
        cleaned = f"/{cleaned}"
    return f"{BASE_URL}{cleaned}"


def normalize_category(category: str | None) -> str:
    """Match tools.tds.wiki category normalization."""
    cleaned = (category or "Unknown").strip()
    if not cleaned or cleaned in ("Unknown", "Tutorial"):
        return "Other"
    return cleaned


def normalize_difficulty(difficulty: str | None) -> str:
    """Match tools.tds.wiki difficulty normalization."""
    cleaned = "".join((difficulty or "").split())
    if cleaned in ALL_DIFFICULTIES:
        return cleaned
    return ""


def is_map_compatible_with_mode(gamemap: GameMap, mode: GameMode | None) -> bool:
    """Mirror de(map, mode) from tools.tds.wiki/misc/randomizer/."""
    if mode is None:
        return True
    if mode.mode_type == "special":
        return gamemap.name.lower() == mode.name.lower()
    if mode.name.lower() == "hardcore":
        return normalize_category(gamemap.category) == "Hardcore"
    return normalize_category(gamemap.category) in REGULAR_MAP_CATEGORIES


def filter_maps(
    maps: Iterable[GameMap],
    *,
    mode: GameMode | None = None,
    included_categories: Sequence[str] = DEFAULT_MAP_CATEGORIES,
    included_difficulties: Sequence[str] = ALL_DIFFICULTIES,
) -> list[GameMap]:
    """Filter maps by category, difficulty, and optional gamemode compatibility."""
    category_set = {normalize_category(c) for c in included_categories}
    difficulty_set = {normalize_difficulty(d) for d in included_difficulties if normalize_difficulty(d)}

    result: list[GameMap] = []
    for item in maps:
        if not item.name:
            continue
        if normalize_category(item.category) not in category_set:
            continue
        diff = normalize_difficulty(item.difficulty)
        if diff and diff not in difficulty_set:
            continue
        if not is_map_compatible_with_mode(item, mode):
            continue
        result.append(item)
    return result


def filter_towers(towers: Iterable[Tower], filters: RandomizerFilters) -> list[Tower]:
    """Filter towers according to exclusion toggles."""
    result: list[Tower] = []
    for tower in towers:
        if filters.exclude_exclusive and tower.is_exclusive:
            continue
        if filters.exclude_golden and tower.is_golden:
            continue
        if filters.exclude_evolved and tower.is_evolved:
            continue
        if filters.exclude_removed and tower.is_removed:
            continue
        result.append(tower)
    return result


def build_share_url(gamemap: GameMap | None, mode: GameMode | None, towers: Sequence[Tower]) -> str:
    """Build a tools.tds.wiki/misc/randomizer/ URL encoding the rolled result."""
    params: dict[str, str] = {}
    if gamemap is not None:
        params["map"] = gamemap.name
    if mode is not None:
        params["mode"] = mode.name
    if towers:
        payload = json.dumps([t.name for t in towers], separators=(",", ":"))
        params["towers"] = base64.b64encode(payload.encode("utf-8")).decode("ascii")
    if not params:
        return RANDOMIZER_PAGE_URL
    return f"{RANDOMIZER_PAGE_URL}?{urlencode(params)}"


def roll_challenge(
    dataset: TDSDataset,
    filters: RandomizerFilters | None = None,
    *,
    rng: random.Random | None = None,
) -> ChallengeResult:
    """Roll a random Gamemode, Map, and Loadout using tools.tds.wiki logic."""
    cfg = filters or RandomizerFilters()
    chooser = rng or random.Random()
    notes: list[str] = []

    selected_mode: GameMode | None = None
    selected_map: GameMap | None = None

    preselected_mode_obj = (
        next((m for m in dataset.modes if m.name.lower() == cfg.preselect_mode.strip().lower()), None)
        if cfg.preselect_mode
        else None
    )
    if cfg.preselect_mode and preselected_mode_obj is None:
        notes.append(f"Gamemode '{cfg.preselect_mode}' was not found; falling back to random.")

    preselected_map_obj = (
        next((m for m in dataset.maps if m.name.lower() == cfg.preselect_map.strip().lower()), None)
        if cfg.preselect_map
        else None
    )
    if cfg.preselect_map and preselected_map_obj is None:
        notes.append(f"Map '{cfg.preselect_map}' was not found; falling back to random.")

    # 1. Pick Gamemode
    if dataset.modes:
        if preselected_mode_obj is not None:
            selected_mode = preselected_mode_obj
        elif preselected_map_obj is not None:
            compatible_modes = [
                m
                for m in dataset.modes
                if filter_maps(
                    [preselected_map_obj],
                    mode=m,
                    included_categories=ALL_MAP_CATEGORIES,
                    included_difficulties=ALL_DIFFICULTIES,
                )
            ]
            selected_mode = chooser.choice(compatible_modes) if compatible_modes else chooser.choice(dataset.modes)
        else:
            valid_modes = [
                m
                for m in dataset.modes
                if filter_maps(
                    dataset.maps,
                    mode=m,
                    included_categories=cfg.map_categories,
                    included_difficulties=cfg.map_difficulties,
                )
            ]
            if valid_modes:
                selected_mode = chooser.choice(valid_modes)
            else:
                selected_mode = chooser.choice(dataset.modes)

    # 2. Pick Map
    if preselected_map_obj is not None:
        if selected_mode is None or is_map_compatible_with_mode(preselected_map_obj, selected_mode):
            selected_map = preselected_map_obj
        else:
            notes.append(
                f"Map '{preselected_map_obj.name}' is not compatible with '{selected_mode.name}'; rolled a compatible map instead."
            )

    if selected_map is None and dataset.maps:
        candidate_maps = filter_maps(
            dataset.maps,
            mode=selected_mode,
            included_categories=cfg.map_categories,
            included_difficulties=cfg.map_difficulties,
        )
        if not candidate_maps:
            # Fallback for pools like Event/Story/PVP/Sandbox that have no dedicated mode in modes.json
            candidate_maps = filter_maps(
                dataset.maps,
                mode=None,
                included_categories=cfg.map_categories,
                included_difficulties=cfg.map_difficulties,
            )
            if candidate_maps and selected_mode is not None:
                notes.append(
                    f"Selected map pool has no direct mode match for '{selected_mode.name}'; keeping filtered map."
                )
        if candidate_maps:
            selected_map = chooser.choice(candidate_maps)
        else:
            notes.append("No maps match the current filters.")

    # 3. Pick Towers (pre-selected first, then fill remaining slots randomly)
    tower_by_lower = {t.name.lower(): t for t in dataset.towers}
    preselected: list[Tower] = []
    seen_towers: set[str] = set()
    for raw_name in cfg.preselect_towers:
        cleaned = raw_name.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen_towers:
            continue
        matched = tower_by_lower.get(key)
        if matched is None:
            notes.append(f"Tower '{cleaned}' was not found; skipped.")
            continue
        seen_towers.add(key)
        preselected.append(matched)
        if len(preselected) >= cfg.loadout_size:
            break

    remaining_slots = max(0, cfg.loadout_size - len(preselected))
    available_towers = [t for t in filter_towers(dataset.towers, cfg) if t.name.lower() not in seen_towers]
    fill_count = min(remaining_slots, len(available_towers))
    random_fill = chooser.sample(available_towers, fill_count) if fill_count > 0 else []
    selected_towers = tuple(preselected + random_fill)

    if len(selected_towers) < cfg.loadout_size:
        notes.append(f"Only {len(selected_towers)}/{cfg.loadout_size} towers match the current filters.")

    share_url = build_share_url(selected_map, selected_mode, selected_towers)
    return ChallengeResult(
        gamemode=selected_mode,
        gamemap=selected_map,
        towers=selected_towers,
        share_url=share_url,
        notes=tuple(notes),
    )


class TDSRandomizerClient:
    """Fetches and caches live data from https://tools.tds.wiki/."""

    def __init__(self, *, cache_ttl_seconds: int = 21600) -> None:
        self._cache_ttl_seconds = cache_ttl_seconds
        self._dataset: TDSDataset | None = None
        self._lock = asyncio.Lock()
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=20)
            connector = aiohttp.TCPConnector(limit=10)
            headers = {
                "User-Agent": "TDS-Randomizer-DiscordBot/1.0 (+https://tools.tds.wiki/misc/randomizer/)",
                "Accept": "application/json",
            }
            self._session = aiohttp.ClientSession(
                timeout=timeout,
                connector=connector,
                headers=headers,
                trust_env=True,
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def get_dataset(self, *, force_refresh: bool = False) -> TDSDataset:
        """Return cached dataset or fetch fresh JSON from tools.tds.wiki."""
        now = time.monotonic()
        if (
            not force_refresh
            and self._dataset is not None
            and (now - self._dataset.fetched_at) < self._cache_ttl_seconds
        ):
            return self._dataset

        async with self._lock:
            now = time.monotonic()
            if (
                not force_refresh
                and self._dataset is not None
                and (now - self._dataset.fetched_at) < self._cache_ttl_seconds
            ):
                return self._dataset

            try:
                dataset = await self._fetch_from_web()
                self._dataset = dataset
                logger.info(
                    "Fetched TDS data: %d towers, %d maps, %d modes.",
                    len(dataset.towers),
                    len(dataset.maps),
                    len(dataset.modes),
                )
                return dataset
            except Exception:
                if self._dataset is not None:
                    logger.warning("Failed to refresh TDS data; falling back to stale cache.", exc_info=True)
                    return self._dataset
                raise

    async def _fetch_from_web(self) -> TDSDataset:
        session = await self._get_session()
        async with session.get(RANDOMIZER_DATA_URL) as data_resp:
            data_resp.raise_for_status()
            raw_data = await data_resp.json(content_type=None)

        async with session.get(MODES_DATA_URL) as modes_resp:
            modes_resp.raise_for_status()
            raw_modes = await modes_resp.json(content_type=None)

        towers = [
            Tower(
                name=str(item["name"]),
                image_url=resolve_image_url(item.get("imageUrl")),
                category=str(item.get("category") or "Unknown"),
                is_golden=bool(item.get("isGolden", False)),
                is_exclusive=bool(item.get("isExclusive", False)),
                is_removed=bool(item.get("isRemoved", False)),
                is_evolved=bool(item.get("isEvolved", False)),
            )
            for item in raw_data.get("towers", {}).get("items", [])
            if item.get("name")
        ]

        maps = [
            GameMap(
                name=str(item["name"]),
                image_url=resolve_image_url(item.get("imageUrl")),
                difficulty=str(item.get("difficulty") or "Unknown"),
                category=str(item.get("category") or "Unknown"),
            )
            for item in raw_data.get("maps", {}).get("items", [])
            if item.get("name")
        ]

        modes = [
            GameMode(
                name=str(item["name"]),
                image_url=resolve_image_url(item.get("imageUrl")),
                mode_type=str(item.get("type") or "regular"),
            )
            for item in raw_modes
            if item.get("name")
        ]

        return TDSDataset(
            towers=towers,
            maps=maps,
            modes=modes,
            fetched_at=time.monotonic(),
        )

    async def roll(self, filters: RandomizerFilters | None = None) -> ChallengeResult:
        """Fetch/reuse dataset and roll a challenge."""
        dataset = await self.get_dataset()
        return roll_challenge(dataset, filters)
