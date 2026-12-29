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
from ..world_history.repairs import RepairHistory, repair_history
from ..world_history.requests import reported_orders
from ..simulation.adventure_objectives import current_injuries, dispatch_rescue
from ..simulation.adventure_transaction import restore_start_rng_on_failure
from ..simulation.adventure_travel import route_duration
from ..simulation.roadwork import outward_shortcut
from .distress import DistressMessage, read_message
from .inscription_studies import possible_rescue_words

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..adventure.itinerary import TravelLeg
    from ..character import Character
    from ..world import World
    from ..simulation.engine import Simulator


@dataclass(frozen=True)
class RescueRoad:
    reopening_id: str
    route_id: str
    origin_id: str
    destination_id: str
    builder_id: str
    builder: str
    outbound_days_saved: int | None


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
    last_crossing_id: str | None = None
    road: RescueRoad | None = None

    def has_integer_estimates(self) -> bool:
        # Dataclass equality alone also accepts True and 1.0 in place of 1.
        if any(type(n) is not int for n in (self.treatment_day, self.return_day, self.possible_words)):
            return False
        if self.road is None:
            return True
        if not isinstance(self.road, RescueRoad):
            return False
        saved = self.road.outbound_days_saved
        return saved is None or type(saved) is int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RescueCall:
    report_id: str
    target_id: str
    site_id: str
    plans: tuple[RescuePlan, ...]
    blocked: str | None
    message: DistressMessage | None = None

    def to_dict(self) -> dict[str, Any]:
        result = {**vars(self), "plans": [plan.to_dict() for plan in self.plans]}
        if self.message:
            result["message"] = self.message.to_dict()
        else:
            result.pop("message")
        return result


def _can_lead(world: World, actor: Character, patient: Character) -> bool:
    # Legacy saves have no expedition age gate. A new player order still needs a mature leader.
    stages = life_stages(actor, world)
    return ((stages.enabled or stages.mature(actor.age)) and actor.alive and actor.injury_status == "none"
            and actor.active_adventure_id is None and actor.char_id != patient.char_id
            and actor.get_relationship(patient.char_id) >= -20
            and can_depart(actor, world, leader=True, purpose="rescue"))


def _crossings_to_base(world: World, repairs: list[RepairHistory]) -> dict[str, str]:
    """A recorded arrival here survives even when the completed journeys have been discarded."""
    latest: dict[str, tuple[int, str]] = {}
    for row in repairs:
        event = row.first_crossing
        if not event or not event.primary_actor_id:
            continue
        actor = world.get_character_by_id(event.primary_actor_id)
        if actor and actor.location_id == event.location_id:
            previous = latest.get(actor.char_id)
            if not previous or previous[0] <= event.absolute_day:
                latest[actor.char_id] = (event.absolute_day, event.record_id)
    return {actor_id: entry[1] for actor_id, entry in latest.items()}


def _rescue_road(
    network: dict[str, tuple[TravelLeg, ...]], openings: dict[str, RepairHistory],
    actor: Character, path: list[TravelLeg], outbound: int, travel: int, scout: float,
) -> RescueRoad | None:
    """One verifiable reason the outward route is shorter. Never sum overlapping detours."""
    for leg in path:
        if not leg.route_id or leg.route_id not in openings:
            continue
        row = openings[leg.route_id]
        builder = row.work.primary_actor_id
        if not builder or actor.char_id == builder:
            continue
        saved, segment = outward_shortcut(
            network, leg, (actor.location_id, path[-1].destination), outbound,
            travel, PACE_DURATION[RESCUE_PACE], scout,
        )
        if (saved is None or saved > 0) and (segment is None or segment > 0):
            return RescueRoad(row.reopening.record_id, leg.route_id, leg.origin, leg.destination,
                              builder, row.work.render_params["name"], saved)
    return None


def _call(
    sim: Simulator, patient: Character, report_id: str, network: dict[str, tuple[TravelLeg, ...]],
    openings: dict[str, RepairHistory], arrivals: dict[str, str],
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
            road = _rescue_road(network, openings, actor, path, days, travel, scout)
            plans.append(RescuePlan(report_id, patient.char_id, site, actor.char_id, actor.location_id,
                                    treatment, home, last_crossing_id=arrivals.get(actor.char_id), road=road))
    if words := possible_rescue_words(world, patient, {p.leader_id for p in plans}):
        plans = [replace(plan, possible_words=words.get(plan.leader_id, 0)) for plan in plans]
    plans.sort(key=lambda plan: (plan.treatment_day, plan.leader_id))
    return RescueCall(report_id, patient.char_id, site, tuple(plans), None if plans else blocked,
                      read_message(sim, report_id, plans))


def rescue_calls(sim: Simulator) -> list[RescueCall]:
    """Only reports linked to the player's own expedition reach beyond ordinary rumor range."""
    world = sim.world
    injuries = current_injuries(world)
    orders = reported_orders(world, [event for _, event in injuries])
    if not orders:
        return []
    network = capture_travel_network(world)
    repairs = repair_history(world)
    openings = {row.reopening.render_params["route_id"]: row for row in repairs if row.status == "open"}
    arrivals = _crossings_to_base(world, repairs)
    return [_call(sim, patient, event.record_id, network, openings, arrivals)
            for patient, event in injuries if event.record_id in orders]


@restore_start_rng_on_failure
def start_rescue(sim: Simulator, plan: RescuePlan, *, first_exit_id: str | None = None) -> AdventureRun:
    """Recheck evidence, availability and the itinerary before consuming an adventure id."""
    if (not isinstance(plan, RescuePlan) or not plan.has_integer_estimates()
            or not any(plan in call.plans for call in rescue_calls(sim))):
        raise ValueError("Unknown or stale rescue plan")
    leader = sim.world.get_character_by_id(plan.leader_id)
    target = sim.world.get_character_by_id(plan.target_id)
    return dispatch_rescue(sim, [leader], target, plan.report_id, requested=True, first_exit_id=first_exit_id)
