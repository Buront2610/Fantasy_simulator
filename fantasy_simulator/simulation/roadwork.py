"""Commit one repair with its delivery, and explain a later party's actual crossing."""

from dataclasses import replace
from typing import Any

from ..adventure.itinerary import TravelLeg
from ..adventure.results import AdventureStepResult, step_fact_result
from ..adventure.roadwork import latest_route_change
from ..adventure.roles import capability
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..adventure.schedule import PACE_DURATION, mission_intervals
from ..assets.roadwork import validate_repair_events
from ..world_event.queries import recent_records
from .adventure_travel import _leg_days, plan_departure, route_duration


class RoadChangeSnapshot:
    """The ordinary party transaction already covers both endpoints and the event index."""

    def __init__(self, world: Any, route: Any) -> None:
        self.route = route
        self.blocked = route.blocked
        self.languages = world._language_runtime_states
        self.language_history = list(world.language_evolution_history)
        self.names = list(world.location_name_history)
        self.sites = [(site, site.generated_endonym, list(site.aliases)) for site in world.grid.values()]

    def restore(self, world: Any) -> None:
        self.route.blocked = self.blocked
        world._language_runtime_states = self.languages
        world.language_evolution_history[:] = self.language_history
        world.location_name_history[:] = self.names
        world._language_engine = None
        for site, name, aliases in self.sites:
            site.generated_endonym, site.aliases = name, aliases


def commit_repair(sim: Any, run: Any, transaction: Any) -> None:
    order = run.objective.cargo.repair
    world = sim.world
    route = next(edge for edge in world.get_routes_for_site(run.destination) if edge.route_id == order.route_id)
    transaction.road_change = RoadChangeSnapshot(world, route)
    key = f"cargo:{run.adventure_id}:deliver"
    receipt = world.assets.operations[key]
    opened = world.apply_route_blocked_change(
        order.route_id, False, month=sim.current_month, day=sim.current_day,
        recording=sim._world_change_recording(), cause_event_id=receipt["event_id"],
    )
    if opened is None or route.blocked:
        raise ValueError("Repair did not reopen the route")
    validate_repair_events(world, key, receipt, {record.record_id: record for record in world.event_records})
    run.related_event_ids.append(opened.record_id)
    # The carrier can use the repaired link on this very return trip.
    plan_departure(capture_travel_network(world), run, sim.elapsed_days + 1,
                   members=[world.get_character_by_id(run.character_id)])


def _alternative_days(
    network: Any, route: TravelLeg, interval: int, pace: float, scout: float,
    *, journey: tuple[str, str] | None = None,
) -> int | None:
    start, end = journey or (route.origin, route.destination)
    without = {site: tuple(edge for edge in links if edge.route_id != route.route_id)
               for site, links in network.items()}
    detour = shortest_itinerary(without, start, end)
    if not detour:
        return None
    return route_duration(detour, interval, pace, scout)


def exploration_shortcut(
    sim: Any, network: Any, actor: Any, destination: str, outbound: int, leg: TravelLeg,
) -> tuple[int | None, int | None]:
    """Compare this leg AND the whole outward trip. A detour may bypass both endpoints."""
    interval, _ = mission_intervals("explore", sim._adventure_interval(),
                                    sim.world._setting_bundle.world_definition.route_days_per_cost)
    pace, scout = PACE_DURATION["standard"], capability([actor], "scout").score
    return outward_shortcut(network, leg, (actor.location_id, destination), outbound, interval, pace, scout)


def outward_shortcut(
    network: dict[str, tuple[TravelLeg, ...]], leg: TravelLeg, journey: tuple[str, str],
    outbound: int, interval: int, pace: float, scout: float,
) -> tuple[int | None, int | None]:
    """Remove just one repair. None means the destination or segment has no alternative."""
    alternate = _alternative_days(network, leg, interval, pace, scout, journey=journey)
    detour = _alternative_days(network, leg, interval, pace, scout)
    return (None if alternate is None else alternate - outbound,
            None if detour is None else detour - _leg_days(leg, interval, pace, scout))


def _recent_repair(world: Any, run: Any, route_id: str) -> tuple[Any, Any] | None:
    receipts = {op["event_id"] for op in world.assets.operations.values()
                if op["kind"] == "road_repair" and op["repair"]["route_id"] == route_id}
    if not receipts:
        return None
    opened = latest_route_change(world, route_id)
    if opened is None or opened.kind != "route_reopened":
        return None
    causes = recent_records(world.event_records, opened.cause_event_ids)
    work = next((cause for cause in causes
                 if cause.kind == "adventure_road_repaired" and cause.record_id in receipts), None)
    if work is None or work.render_params.get("repair", {}).get("route_id") != route_id:
        return None
    if any(event.kind == "adventure_repaired_crossing" and opened.record_id in event.cause_event_ids
           for event in recent_records(world.event_records, run.related_event_ids)):
        return None
    return opened, work


def repaired_crossing(world: Any, run: Any, network: Any) -> dict[str, Any] | None:
    """Compare this leg to its current alternative, never to an imagined rescue outcome."""
    trip = run.itinerary
    if trip is None or trip.active_leg is None or not trip.active_leg.route_id:
        return None
    leg = trip.active_leg
    repair = _recent_repair(world, run, leg.route_id)
    if repair is None:
        return None
    opened, work = repair
    if opened.absolute_day > trip.departure_tick:
        return None
    members = [world.get_character_by_id(mid) for mid in run.member_ids]
    pace = PACE_DURATION[run.objective.pace] if run.objective else 1.0
    scout = capability(members, "scout").score if run.objective else 0.0
    detour = _alternative_days(network, leg, run.schedule.route_days, pace, scout)
    elapsed = trip.arrival_tick - trip.departure_tick
    if detour is not None and detour <= elapsed:
        return None
    return {"name": run.character_name, "builder": work.render_params["name"], "builder_id": work.primary_actor_id,
            "route_id": leg.route_id, "origin": world.location_name(leg.origin),
            "destination": world.location_name(leg.destination), "days": elapsed,
            "days_saved": detour - elapsed if detour is not None else None, "reopening_id": opened.record_id}


def record_crossing(run: Any, result: AdventureStepResult, params: dict[str, Any]) -> AdventureStepResult:
    key = "summary_adventure_repaired_crossing" if params["days_saved"] else "summary_adventure_reconnected"
    crossing = step_fact_result(run, "adventure_repaired_crossing", key, params,
                                location_id=run.itinerary.current_site_id, severity=2)
    fact = crossing.facts[0]
    causes = tuple(dict.fromkeys((*fact.cause_event_ids, params["reopening_id"])))
    run._record(fact.description, fact.description)
    return replace(result, facts=(*result.facts, replace(fact, cause_event_ids=causes)),
                   summaries=(*result.summaries, fact.description))
