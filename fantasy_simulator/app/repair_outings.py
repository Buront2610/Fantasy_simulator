"""Actual exploration orders that could use a paid repair nobody else has crossed yet."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..adventure.itinerary import TravelLeg
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..simulation.roadwork import exploration_shortcut
from ..world_history.repairs import repair_history
from .exploration import ExplorationPlan, exploration_leaders, exploration_options

if TYPE_CHECKING:
    from ..character import Character
    from ..simulation import Simulator
    from ..world_history.repairs import RepairHistory


@dataclass(frozen=True)
class RepairOuting:
    reopening_id: str
    builder_id: str
    route_id: str
    leg_origin: str
    leg_destination: str
    plan: ExplorationPlan
    outbound_days_saved: int | None
    leg_days_saved: int | None

    def lowest_hazard(self) -> tuple[str, float]:
        choices = (("press_on", self.plan.swift), ("proceed_cautiously", self.plan.cautious))
        return min(((mode, risk.hazard_percent) for mode, risk in choices if risk.hazard_percent is not None),
                   key=lambda item: item[1])

    def to_dict(self) -> dict[str, Any]:
        return {**vars(self), "plan": self.plan.to_dict()}


def _shortlist(options: list[RepairOuting]) -> list[RepairOuting]:
    """Offer the earliest arrival and an alternative only when it cuts exposure at the site."""
    if not options:
        return []
    fastest = min(options, key=lambda row: row.plan.travel.outbound)
    safest = min(options, key=lambda row: (row.lowest_hazard()[1], row.plan.travel.outbound))
    return [fastest, safest] if safest.lowest_hazard()[1] < fastest.lowest_hazard()[1] else [fastest]


def _options_for_leader(
    sim: Simulator, leader: Character, network: dict[str, tuple[TravelLeg, ...]], openings: dict[str, RepairHistory],
) -> list[RepairOuting]:
    results = []
    for plan in exploration_options(sim, leader.char_id):
        if plan.cautious.hazard_percent is None and plan.swift.hazard_percent is None:
            continue
        path = shortest_itinerary(network, leader.location_id, plan.destination)
        for leg in path or ():
            if not leg.route_id or leg.route_id not in openings:
                continue
            row = openings[leg.route_id]
            builder = row.work.primary_actor_id
            if not builder or leader.char_id == builder:
                continue
            outward, segment = exploration_shortcut(sim, network, leader, plan.destination, plan.travel.outbound, leg)
            if (outward is not None and outward <= 0) or (segment is not None and segment <= 0):
                continue
            results.append(RepairOuting(
                reopening_id=row.reopening.record_id, builder_id=builder, route_id=leg.route_id,
                leg_origin=leg.origin, leg_destination=leg.destination, plan=plan,
                outbound_days_saved=outward, leg_days_saved=segment,
            ))
    return results


def repair_outings(sim: Simulator) -> list[RepairOuting]:
    """Offer only real, unclaimed finds. Observing a route never reserves it or triggers an encounter."""
    world = sim.world
    openings = {row.reopening.render_params["route_id"]: row for row in reversed(repair_history(world))
                if row.status == "open" and row.first_crossing is None}
    if not openings:
        return []
    network = capture_travel_network(world)
    offers: dict[str, list[RepairOuting]] = {key: [] for key in openings}
    for leader in exploration_leaders(sim):
        for offer in _options_for_leader(sim, leader, network, openings):
            offers[offer.route_id].append(offer)
    return [offer for rows in offers.values() for offer in _shortlist(rows)]
