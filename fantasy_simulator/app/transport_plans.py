"""Cargo the player may dispatch and the destinations that currently have a valid route."""

from typing import Any

from ..adventure.cargo_model import CARGO_CAPACITY
from ..adventure.roadwork import available_repairs
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..character_model.life_stages import can_depart
from ..simulation.transport_plans import RepairForecast

__all__ = ["RepairForecast", "cargo_destinations", "cargo_options"]


def cargo_options(world: Any) -> list[tuple[Any, str, str, int]]:
    options = []
    for (resource, owner, holder), quantity in sorted(world.assets.stocks.items()):
        if owner.kind != "character" or quantity < 1:
            continue
        carrier = world.get_character_by_id(owner.reference_id)
        if carrier is None or not carrier.alive or carrier.injury_status != "none" or carrier.active_adventure_id:
            continue
        if not can_depart(carrier, world, leader=True, purpose="transport"):
            continue
        if holder not in (owner, AssetRef("site", carrier.location_id)):
            continue
        options.append((carrier, resource, holder.kind, min(quantity, CARGO_CAPACITY)))
    return options


def cargo_destinations(world: Any, carrier: Any, resource: str, available: int) -> tuple[list[str], list[RepairOrder]]:
    sites = sorted(site for site in world.reachable_location_ids(carrier.location_id) if site != carrier.location_id)
    repairs = available_repairs(world, sites) if resource == "moon_silver" and available >= ROAD_SILVER else []
    return sites, repairs
