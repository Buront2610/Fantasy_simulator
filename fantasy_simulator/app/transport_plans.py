"""Cargo the player may dispatch and the destinations that currently have a valid route."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from ..adventure.cargo_model import CARGO_CAPACITY, CargoLoad
from ..adventure.constants import CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY
from ..adventure.roadwork import available_repairs
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..character_model.life_stages import can_depart
from ..simulation.adventure_travel import TransportEstimate
from ..simulation.cargo_dispatch import cargo_run
from ..simulation.choice_estimates import first_work_estimate
from ..simulation.transport_plans import RepairForecast

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..character import Character
    from ..simulation.engine import Simulator
    from ..world import World
    from ..world_event.models import WorldEventRecord

__all__ = [
    "RepairForecast", "SurveyRepair", "WorkHazards", "cargo_destinations", "cargo_options", "repair_hazards",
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
    if resource != "moon_silver" or available < ROAD_SILVER:
        return sites, []
    # Keep existing destination numbers and never offer a delivery to the origin itself.
    return sites, available_repairs(world, sites) + available_repairs(world, [carrier.location_id])


def surveyed_orders(world: World) -> dict[RepairOrder, WorldEventRecord]:
    """Keep the latest inspection of each specific closure and approach."""
    return {RepairOrder.from_dict(note.render_params["survey"]): note
            for note in world.get_events_by_kind("inscription_studied") if note.render_params.get("survey")}


@dataclass(frozen=True)
class WorkHazards:
    uninterrupted: float | None
    press_on: float | None
    proceed_cautiously: float | None


def _preview_run(
    sim: Simulator, carrier: Character, source: str, forecast: RepairForecast, survey_id: str | None,
    *, cautious_work: bool = False,
) -> AdventureRun:
    destination = sim.world.get_location_by_id(forecast.order.destination)
    if destination is None:
        raise ValueError("Missing repair destination")
    cargo = CargoLoad("moon_silver", ROAD_SILVER, source, repair=forecast.order, survey_id=survey_id,
                      cautious_work=cautious_work)
    return cargo_run(carrier, destination, sim.world.year, cargo, adventure_id="preview")


def repair_hazards(
    sim: Simulator, carrier: Character, source: str, forecast: RepairForecast, *, survey_id: str | None = None,
) -> WorkHazards:
    run = _preview_run(sim, carrier, source, forecast, survey_id)

    def percent(option: str | None) -> float | None:
        return first_work_estimate(sim.world, run, forecast.transport, sim.elapsed_days + 1, option).hazard_percent

    return WorkHazards(percent(None), percent(CHOICE_PRESS_ON), percent(CHOICE_PROCEED_CAUTIOUSLY))


@dataclass(frozen=True)
class PlannedWork:
    transport: TransportEstimate
    hazard_percent: float | None

    def to_dict(self, forecast: RepairForecast) -> dict[str, Any]:
        opening = self.transport.objective_day
        return {
            "handling": self.transport.handling, "hazard_percent": self.hazard_percent,
            "opening_day": opening, "completion_day": self.transport.completion_day,
            "home_days": {party.adventure_id: party.home_day(opening) for party in forecast.waiting},
        }


def _cautious_work(
    sim: Simulator, carrier: Character, source: str, forecast: RepairForecast, survey_id: str,
) -> PlannedWork:
    run = _preview_run(sim, carrier, source, forecast, survey_id, cautious_work=True)
    travel = forecast.transport
    work = first_work_estimate(sim.world, run, travel, sim.elapsed_days + 1, None)
    if work.action != "work" or work.days is None:
        raise ValueError("Missing work schedule for surveyed repair")
    return PlannedWork(travel._replace(handling=work.days), work.hazard_percent)


@dataclass(frozen=True)
class SurveyRepair:
    survey_id: str
    reader: str
    carrier_id: str
    carrier: str
    source_kind: str
    forecast: RepairForecast
    elapsed_days: int
    hazard_percent: WorkHazards
    cautious_work: PlannedWork

    def to_dict(self) -> dict[str, Any]:
        return {
            **vars(self), "forecast": self.forecast.to_dict(), "hazard_percent": asdict(self.hazard_percent),
            "cautious_work": self.cautious_work.to_dict(self.forecast),
        }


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
                forecast = sim.preview_road_repair(actor, order)
                options.append(SurveyRepair(
                    note.record_id, note.render_params["reader"], actor.char_id, actor.name, source,
                    forecast, sim.elapsed_days, repair_hazards(sim, actor, source, forecast, survey_id=note.record_id),
                    _cautious_work(sim, actor, source, forecast, note.record_id),
                ))
    return sorted(options, key=lambda item: item.forecast.opening_day())


def start_survey_repair(sim: Simulator, offer: SurveyRepair, *, cautious_work: bool = False) -> AdventureRun:
    if offer not in surveyed_repairs(sim):
        raise ValueError("Stale survey repair")
    order = offer.forecast.order
    return sim.start_cargo_transport(offer.carrier_id, order.destination, "moon_silver", ROAD_SILVER,
                                     source_kind=offer.source_kind, repair=order, survey_id=offer.survey_id,
                                     cautious_work=cautious_work)
