"""A player can act on the last confirmed injury of a party they directed."""

from __future__ import annotations

from copy import copy
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any

from ..adventure.rescue import RESCUE_PACE, after_treatment
from ..adventure.roles import capability
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..adventure.schedule import PACE_DURATION, mission_intervals, work_duration
from ..character_model.life_stages import can_depart, life_stages
from ..world_history.requests import reported_orders
from ..simulation.adventure_objectives import current_injuries, dispatch_rescue
from ..simulation.adventure_transaction import restore_start_rng_on_failure
from ..simulation.adventure_travel import route_duration
from .inscription_studies import possible_rescue_words

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..adventure.itinerary import TravelLeg
    from ..character import Character
    from ..world import World
    from ..simulation.engine import Simulator


@dataclass(frozen=True)
class RescuePlan:
    report_id: str
    target_id: str
    site_id: str
    leader_id: str
    origin_id: str
    treatment_day: int
    return_day: int
    possible_words: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RescueCall:
    report_id: str
    target_id: str
    site_id: str
    plans: tuple[RescuePlan, ...]
    blocked: str | None

    def to_dict(self) -> dict[str, Any]:
        return {**vars(self), "plans": [plan.to_dict() for plan in self.plans]}


def _can_lead(world: World, actor: Character, patient: Character) -> bool:
    # Legacy saves have no expedition age gate. A new player order still needs a mature leader.
    stages = life_stages(actor, world)
    return ((stages.enabled or stages.mature(actor.age)) and actor.alive and actor.injury_status == "none"
            and actor.active_adventure_id is None and actor.char_id != patient.char_id
            and actor.get_relationship(patient.char_id) >= -20
            and can_depart(actor, world, leader=True, purpose="rescue"))


def _call(
    sim: Simulator, patient: Character, report_id: str, network: dict[str, tuple[TravelLeg, ...]],
) -> RescueCall:
    world = sim.world
    site = patient.location_id
    plans = []
    blocked = "no_leader"
    if sim.adventure_steps_per_year <= 0:
        blocked = "disabled"
    elif sim.get_pending_adventure_choices():
        blocked = "decision"
    else:
        travel, work = mission_intervals("rescue", sim._adventure_interval(),
                                         world._setting_bundle.world_definition.route_days_per_cost)
        pace = PACE_DURATION[RESCUE_PACE]
        # A rescue adds the treated patient to the party before the first return leg.
        returning = copy(patient)
        returning.injury_status = after_treatment(patient.injury_status)
        for actor in world.characters:
            if not _can_lead(world, actor, patient):
                continue
            blocked = "no_route"
            path = shortest_itinerary(network, actor.location_id, site)
            back = shortest_itinerary(network, site, actor.location_id)
            if path is None or back is None:
                continue
            scout = capability([actor], "scout").score
            together = capability([actor, returning], "scout").score
            # Dispatch is day one. Even two people at the same site need a tick to meet and one to return.
            # The actual deadline covers both routes plus four work intervals, even on very long trips.
            days = max(1, route_duration(path, travel, pace, scout))
            treatment = 1 + days + work_duration(work, RESCUE_PACE)
            home = treatment + max(1, route_duration(back, travel, pace, together))
            plans.append(RescuePlan(report_id, patient.char_id, site, actor.char_id, actor.location_id,
                                    treatment, home))
    if words := possible_rescue_words(world, patient, {p.leader_id for p in plans}):
        plans = [replace(plan, possible_words=words.get(plan.leader_id, 0)) for plan in plans]
    plans.sort(key=lambda plan: (plan.treatment_day, plan.leader_id))
    return RescueCall(report_id, patient.char_id, site, tuple(plans), None if plans else blocked)


def rescue_calls(sim: Simulator) -> list[RescueCall]:
    """Only reports linked to the player's own expedition reach beyond ordinary rumor range."""
    world = sim.world
    calls = []
    network = None
    injuries = current_injuries(world)
    orders = reported_orders(world, [event for _, event in injuries])
    for patient, event in injuries:
        if event.record_id not in orders:
            continue
        if network is None:
            network = capture_travel_network(world)
        calls.append(_call(sim, patient, event.record_id, network))
    return calls


@restore_start_rng_on_failure
def start_rescue(sim: Simulator, plan: RescuePlan) -> AdventureRun:
    """Recheck evidence, availability and the itinerary before consuming an adventure id."""
    if (not isinstance(plan, RescuePlan) or type(plan.treatment_day) is not int or type(plan.return_day) is not int
            or type(plan.possible_words) is not int
            or not any(plan in call.plans for call in rescue_calls(sim))):
        raise ValueError("Unknown or stale rescue plan")
    leader = sim.world.get_character_by_id(plan.leader_id)
    target = sim.world.get_character_by_id(plan.target_id)
    return dispatch_rescue(sim, [leader], target, plan.report_id, requested=True)
