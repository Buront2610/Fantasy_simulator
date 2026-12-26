"""Resident capacity shared by births and migration."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..character import Character
    from ..world import LocationState, World


BASELINE_POPULATION = 20
LOCATION_POPULATION_CAPACITY = 6


def living_characters(world: "World") -> list["Character"]:
    return [char for char in world.characters if char.alive]


def habitable_locations(world: "World") -> list["LocationState"]:
    """Return locations that can receive long-run resident population."""
    return [
        location for location in world.grid.values()
        if getattr(location, "region_type", "") != "dungeon"
    ]


def population_capacity(world: "World") -> int:
    """Return a soft population capacity for long-run simulation throughput."""
    return max(BASELINE_POPULATION, len(habitable_locations(world)) * LOCATION_POPULATION_CAPACITY)


def has_population_capacity(world: "World") -> bool:
    return len(living_characters(world)) < population_capacity(world)
