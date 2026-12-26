"""Cargo the player may dispatch and the destinations that currently have a valid route."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..adventure.cargo_model import CARGO_CAPACITY
from ..adventure.roadwork import available_repairs
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..character_model.life_stages import can_depart
from ..simulation.transport_plans import RepairForecast

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..simulation.engine import Simulator
    from ..world import World
    from ..world_event.models import WorldEventRecord

__all__ = [
    "RepairForecast", "SurveyRepair", "cargo_destinations", "cargo_options",
    "surveyed_orders", "surveyed_repairs", "start_survey_repair",
]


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


def surveyed_orders(world: World) -> dict[RepairOrder, WorldEventRecord]:
    """Keep the latest inspection of each specific closure and approach."""
    return {RepairOrder.from_dict(note.render_params["survey"]): note
            for note in world.get_events_by_kind("inscription_studied") if note.render_params.get("survey")}


@dataclass(frozen=True)
class SurveyRepair:
    survey_id: str
    reader: str
    carrier_id: str
    carrier: str
    source_kind: str
    forecast: RepairForecast
    elapsed_days: int

    def to_dict(self) -> dict[str, Any]:
        return {**vars(self), "forecast": self.forecast.to_dict()}


def surveyed_repairs(sim: Simulator) -> list[SurveyRepair]:
    """Join real field notes to silver the carrier can take to that exact endpoint."""
    if sim.adventure_steps_per_year <= 0 or sim.get_pending_adventure_choices():
        return []
    reports = surveyed_orders(sim.world)
    if not reports:
        return []
    options = []
    for actor, resource, source, available in cargo_options(sim.world):
        if resource != "moon_silver" or available < ROAD_SILVER:
            continue
        _, orders = cargo_destinations(sim.world, actor, resource, available)
        for order in orders:
            if note := reports.get(order):
                options.append(SurveyRepair(
                    note.record_id, note.render_params["reader"], actor.char_id, actor.name, source,
                    sim.preview_road_repair(actor, order), sim.elapsed_days,
                ))
    return sorted(options, key=lambda item: item.forecast.opening_day())


def start_survey_repair(sim: Simulator, offer: SurveyRepair) -> AdventureRun:
    if offer not in surveyed_repairs(sim):
        raise ValueError("Stale survey repair")
    order = offer.forecast.order
    return sim.start_cargo_transport(offer.carrier_id, order.destination, "moon_silver", ROAD_SILVER,
                                     source_kind=offer.source_kind, repair=order, survey_id=offer.survey_id)
