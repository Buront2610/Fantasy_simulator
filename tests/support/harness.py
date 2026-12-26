"""Shared seeded-world and snapshot helpers for acceptance-style harness tests."""

from __future__ import annotations

import random

from fantasy_simulator.character_creator import CharacterCreator
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World


def build_seeded_world(seed: int, n_chars: int = 6) -> World:
    """Build a seeded world with a stable non-dungeon roster spread."""
    rng = random.Random(seed)
    world = World()
    creator = CharacterCreator()
    location_ids = [loc.id for loc in world.grid.values() if loc.region_type != "dungeon"]
    for _ in range(n_chars):
        char = creator.create_random(rng=rng)
        char.location_id = rng.choice(location_ids)
        world.add_character(char)
    return world


def advance_seeded_expedition(sim: Simulator, months: int, *, legacy: bool) -> Simulator:
    """Replay seed 7 / simulation seed 99 with either generation of the v9 travel clock."""
    if not legacy:
        sim.advance_months(months)
        return sim

    # 769b72d, day 131. Only the schedule and arrival tick differed at departure.
    sim.advance_days(131)
    data = sim.to_dict()
    run, = data["world"]["active_adventures"]
    assert run["itinerary"]["active_leg"]["route_id"] == "route_003"
    assert run["itinerary"]["departure_tick"] == 131
    run["itinerary"]["arrival_tick"] = 491
    run["schedule"] = {
        "deadline_tick": 1571, "initial_provisions": 1440, "interval_days": 180,
        "last_tick": 131, "next_step_tick": 491, "provisions": 1440, "segment_mode": "standard",
    }
    restored = Simulator.from_dict(data)
    restored.advance_days(30 * months - 131)
    return restored


def content_lines(text: str) -> list[str]:
    """Drop separators and blank lines so snapshot assertions stay intent-focused."""
    content: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if set(stripped) <= {"="}:
            continue
        if stripped.startswith("+") and set(stripped) <= {"+", "-"}:
            continue
        content.append(line)
    return content
