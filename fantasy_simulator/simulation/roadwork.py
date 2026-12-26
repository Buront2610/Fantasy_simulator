"""Commit one repair with its delivery, and explain a later party's actual crossing."""

from dataclasses import replace
from typing import Any

from ..adventure.itinerary import TravelLeg
from ..adventure.results import AdventureStepResult, step_fact_result
from ..adventure.roadwork import latest_route_change
from ..adventure.roles import capability
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..adventure.schedule import PACE_DURATION
from ..assets.roadwork import RepairOrder, validate_repair_events
from ..i18n import tr
from .adventure_travel import _leg_days, plan_departure


class RoadChangeSnapshot:
    """The ordinary party transaction already covers both endpoints and the event index."""

    def __init__(self, world: Any, route: Any) -> None:
        self.route = route
        self.blocked = route.blocked
        self.languages = world._language_runtime_states
        self.history = list(world.language_evolution_history)
        self.names = list(world.location_name_history)
        self.sites = [(site, site.generated_endonym, list(site.aliases)) for site in world.grid.values()]

    def restore(self, world: Any) -> None:
        self.route.blocked = self.blocked
        world._language_runtime_states = self.languages
        world.language_evolution_history[:] = self.history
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


def _alternative_days(network: Any, leg: TravelLeg, interval: int, pace: float, scout: float) -> int | None:
    without = {site: tuple(edge for edge in links if edge.route_id != leg.route_id)
               for site, links in network.items()}
    detour = shortest_itinerary(without, leg.origin, leg.destination)
    if not detour:
        return None
    return sum(_leg_days(edge, interval, pace, scout) for edge in detour)


def preview_repair(world: Any, order: RepairOrder, carrier: Any, interval: int) -> str:
    route = next(edge for edge in world.get_routes_for_site(order.destination) if edge.route_id == order.route_id)
    leg = TravelLeg(order.destination, order.other_end, route.distance * route.base_cost, route.route_id)
    scout = capability([carrier], "scout").score
    direct = _leg_days(leg, interval, 1.0, scout)
    detour = _alternative_days(capture_travel_network(world), leg, interval, 1.0, scout)
    if detour is None:
        return tr("repair.reconnect", direct=direct)
    return tr("repair.compare", direct=direct, detour=detour)


def _recent_repair(world: Any, run: Any, route_id: str) -> tuple[Any, Any] | None:
    if not world.get_events_by_kind("adventure_road_repaired"):
        return None
    opened = latest_route_change(world, route_id)
    if opened is None or opened.kind != "route_reopened":
        return None
    work = next((cause for cause in world.get_event_causes(opened.record_id)
                 if cause.kind == "adventure_road_repaired"), None)
    if work is None or work.render_params.get("repair", {}).get("route_id") != route_id:
        return None
    if any(event.kind == "adventure_repaired_crossing" and opened.record_id in event.cause_event_ids
           for key in run.related_event_ids if (event := world.get_event_by_id(key))):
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
