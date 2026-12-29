"""Physical travel on the adventure draft; live state is committed by its caller."""

from typing import Any, NamedTuple
from math import ceil

from ..adventure.itinerary import AdventureItinerary, TravelLeg
from ..adventure.roadwork import is_local_repair
from ..adventure.rewards import drop_casualty_assets
from ..world_topology.connectivity import has_path, open_links
from .adventure_schedule import prepare_scheduled_step
from ..adventure.schedule import PACE_DURATION, mission_intervals
from ..adventure.roles import capability
from ..adventure.results import AdventureFactKind, AdventureStepResult, step_fact_result
from ..adventure.routing import capture_travel_network, leg_is_passable, shortest_itinerary


MAX_RETURN_WAIT_DAYS = 30


def defer_disconnected_return(world: Any, run: Any, tick: int) -> bool:
    """A stationary, unchanged wait has no facts or draws. Avoid a full draft.

    The path cache is derived from the open graph, never from time or object
    identity. A reopened road wakes the party on the very next daily check.
    """
    itinerary = run.itinerary
    if (run.state != "returning" or itinerary is None or not itinerary.waiting_for_route
            or itinerary.waiting_since_tick is None or tick >= itinerary.waiting_since_tick + MAX_RETURN_WAIT_DAYS):
        return False
    leader = world.get_character_by_id(run.character_id)
    if leader is None or not leader.alive or (not world.routes and not world._route_graph_explicit):
        return False
    if has_path(open_links(world.routes), itinerary.current_site_id, run.origin):
        return False
    # A returning schedule can only settle elapsed food here. No party,
    # ledger or event writes occur until a route opens or the wait expires.
    prepare_scheduled_step(run, tick)
    run.schedule.next_step_tick = tick + 1
    return True


def _take_shelter(world: Any, run: Any) -> AdventureStepResult:
    """Close the trip at the real site. No provisions means a rescueable casualty."""
    leader = world.get_character_by_id(run.character_id)
    location_id = run.itinerary.current_site_id
    run.steps_taken += 1
    run.state, run.outcome, run.resolution_year = "resolved", "stranded", world.year
    run.pending_choice = None
    if run.objective is not None and run.objective.status in ("active", "rescued"):
        run.objective.status, run.objective.reason = "failed", "route"
    exhausted = run.schedule.provisions == 0
    operations = []
    if exhausted:
        previous = leader.injury_status
        if previous in ("none", "injured"):
            leader.injury_status = "serious"
        run.injury_member_id, run.injury_status = leader.char_id, leader.injury_status
        operations = drop_casualty_assets(world, run, leader, previous)
    run._clear_member_adventures(world)
    result = step_fact_result(
        run, "adventure_injured" if exhausted else "adventure_route_blocked",
        "summary_adventure_stranded_injured" if exhausted else "summary_adventure_stranded",
        {"name": leader.name, "location": world.location_name(location_id), "asset_operations": operations,
         "wait_days": MAX_RETURN_WAIT_DAYS}, location_id=location_id, severity=3 if exhausted else 2,
    )
    text = result.facts[0].description
    run._record(text, text)
    for member_id in run.member_ids:
        world.get_character_by_id(member_id).add_history(text)
    return result


def _leg_days(leg: TravelLeg, interval: int, pace: float, scout: float) -> int:
    navigation = max(0.8, 1.0 - max(0.0, scout - 50.0) / 250.0)
    return max(1, ceil(leg.cost * interval * pace * navigation))


def route_duration(path: list[TravelLeg], interval: int, pace: float, scout: float) -> int:
    """Round each leg separately, just as when scheduling one departure at a time."""
    return sum(_leg_days(leg, interval, pace, scout) for leg in path)


def party_travel_days(run: Any, members: list[Any], interval: int, path: list[TravelLeg]) -> int:
    """Price the actual party's route, including scout and pace, one rounded leg at a time."""
    pace = PACE_DURATION[run.objective.pace] if run.objective else 1.0
    scout = capability(members, "scout").score if run.objective else 0.0
    return route_duration(path, interval, pace, scout)


def _mission_budget(outward: list[TravelLeg], homeward: list[TravelLeg], travel: int, work: int,
                    *, local_repair: bool = False) -> int:
    # With no legs the crew still checks the site and packs up, one scheduled tick each.
    journey = 2 if local_repair else sum(ceil(leg.cost * travel) for leg in (*outward, *homeward))
    return journey + 4 * work


class TransportEstimate(NamedTuple):
    route: tuple[str, ...]
    outbound: int
    handling: int
    returning: int
    budget: int

    @property
    def on_site(self) -> bool:
        return len(self.route) == 1

    @property
    def approach_days(self) -> int:
        """An on-site inspection takes the tick after dispatch, with no travel leg."""
        return 1 if self.on_site else self.outbound

    @property
    def objective_day(self) -> int:
        return 1 + self.approach_days + self.handling

    @property
    def completion_day(self) -> int:
        return self.objective_day + (1 if self.on_site else self.returning)

    def to_dict(self) -> dict[str, Any]:
        result = {**self._asdict(), "route": list(self.route)}
        if self.on_site:
            result.update(preparation=self.approach_days, cleanup=self.completion_day - self.objective_day)
        return result


def estimate_transport(world: Any, carrier: Any, destination: str, interval: int, *,
                       after_repair: dict[str, tuple[TravelLeg, ...]] | None = None,
                       network: dict[str, tuple[TravelLeg, ...]] | None = None,
                       purpose: str = "transport", swift: bool = False) -> TransportEstimate:
    """Single-carrier estimate. No encounter rolls, bookings, or inventory changes."""
    if network is None:
        network = capture_travel_network(world)
    outward = shortest_itinerary(network, carrier.location_id, destination)
    homeward = shortest_itinerary(network, destination, carrier.location_id)
    if outward is None or homeward is None or (not outward and after_repair is None):
        raise ValueError("No round trip is available")
    # Stock the trip for a failed repair as well. Only a successful job earns the shortcut.
    actual_return = shortest_itinerary(after_repair, destination, carrier.location_id) if after_repair else homeward
    if actual_return is None:
        raise ValueError("Repair forecast requires a return route")
    scout = capability([carrier], "scout").score
    travel, work = mission_intervals(purpose, interval, world._setting_bundle.world_definition.route_days_per_cost)

    def days(legs: list[TravelLeg]) -> int:
        return route_duration(legs, travel, PACE_DURATION["swift" if swift else "standard"], scout)

    return TransportEstimate(
        (carrier.location_id, *(leg.destination for leg in outward)),
        days(outward), work, days(actual_return),
        _mission_budget(outward, homeward, travel, work, local_repair=not outward),
    )


def initialize_itinerary(world: Any, run: Any, tick: int) -> None:
    network = capture_travel_network(world)
    path = shortest_itinerary(network, run.origin, run.destination)
    if path is None:
        raise ValueError("Adventure destination is no longer reachable")
    run.itinerary = AdventureItinerary(run.origin, visited_destination=run.origin == run.destination)
    homeward = shortest_itinerary(network, run.destination, run.origin)
    if homeward is None:
        raise ValueError("No return itinerary is available")
    duration = _mission_budget(path, homeward, run.schedule.route_days, run.schedule.interval_days,
                               local_repair=is_local_repair(run))
    run.schedule.deadline_tick = tick + duration
    stock = duration * len(run.member_ids)
    if run.objective is not None and run.objective.purpose == "rescue":
        # Carry the patient's return rations from departure, independent of pace or treatment success.
        stock += sum(ceil(leg.cost * run.schedule.route_days) for leg in homeward)
    run.schedule.initial_provisions = run.schedule.provisions = stock
    plan_departure(network, run, tick, members=[world.get_character_by_id(mid) for mid in run.member_ids])


def arrive_if_due(world: Any, run: Any, tick: int) -> bool:
    itinerary = run.itinerary
    if itinerary is None or itinerary.active_leg is None:
        return False
    if tick < itinerary.arrival_tick:
        raise ValueError("Cannot apply a travel arrival before its scheduled day")
    blocked = not leg_is_passable(world.travel_network, itinerary.active_leg)
    if not blocked:
        itinerary.current_site_id = itinerary.active_leg.destination
        itinerary.visited_destination |= itinerary.current_site_id == run.destination
        for member_id in run.member_ids:
            world.get_character_by_id(member_id).location_id = itinerary.current_site_id
    itinerary.active_leg = None
    itinerary.departure_tick = itinerary.arrival_tick = None
    itinerary.remaining_legs = []
    return blocked


def travel_step(world: Any, run: Any, *, blocked: bool = False) -> AdventureStepResult | None:
    itinerary = run.itinerary
    if itinerary is None or run.state not in ("traveling", "returning"):
        return None
    target = run.origin if run.state == "returning" else run.destination
    if itinerary.current_site_id == target and not blocked:
        itinerary.waiting_for_route = False
        itinerary.waiting_since_tick = None
        return None
    path = shortest_itinerary(world.travel_network, itinerary.current_site_id, target)
    previously_waiting = itinerary.waiting_for_route
    itinerary.waiting_for_route = path is None
    if path is None and run.state == "traveling":
        run.state = "returning"
    if path is None and previously_waiting and not blocked:
        since = itinerary.waiting_since_tick
        if since is not None and world.tick - since >= MAX_RETURN_WAIT_DAYS:
            return _take_shelter(world, run)
        return AdventureStepResult(run.adventure_id, run.state)
    kind: AdventureFactKind = "adventure_route_blocked" if blocked or path is None else "adventure_travel"
    run.steps_taken += 1
    result = step_fact_result(
        run, kind, f"summary_{kind}",
        {"name": run.character_name, "location": world.location_name(itinerary.current_site_id)},
        location_id=itinerary.current_site_id,
    )
    run._record(result.facts[0].description, result.facts[0].description)
    return result


def plan_departure(network: Any, run: Any, tick: int, *, members: list[Any] | None = None) -> None:
    itinerary = run.itinerary
    if itinerary is None or run.state not in ("traveling", "returning"):
        return
    target = run.origin if run.state == "returning" else run.destination
    path = shortest_itinerary(network, itinerary.current_site_id, target)
    # Replanning a different route starts no new wait until actually isolated.
    if path is not None:
        itinerary.waiting_for_route = False
        itinerary.waiting_since_tick = None
    if not path:
        if path is None and run.state == "returning":
            itinerary.waiting_for_route = True
            if itinerary.waiting_since_tick is None:
                itinerary.waiting_since_tick = tick
        itinerary.remaining_legs = []
        run.schedule.next_step_tick = tick + 1
        return
    itinerary.active_leg, itinerary.remaining_legs = path[0], path[1:]
    itinerary.waiting_for_route = False
    itinerary.departure_tick = tick
    itinerary.arrival_tick = tick + party_travel_days(run, members or [], run.schedule.route_days, path[:1])
    run.schedule.next_step_tick = itinerary.arrival_tick
