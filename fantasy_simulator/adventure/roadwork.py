"""Match a road work order to the exact closure that the owner agreed to repair."""

from typing import Any, Iterable

from ..assets.roadwork import RepairOrder
from .results import AdventureStepResult, step_fact_result

LAND_LINKS = {"road", "trail", "mountain_pass", "river_crossing"}


def latest_route_change(world: Any, route_id: str) -> Any:
    return next((record for record in reversed(world.event_records)
                 if record.kind in ("route_blocked", "route_reopened")
                 and record.render_params.get("route_id") == route_id), None)


def is_local_repair(run: Any) -> bool:
    goal = getattr(run, "objective", None)
    return bool(goal and getattr(goal, "cargo", None) and goal.cargo.repair and run.origin == run.destination)


def assigned_repair(run: Any) -> RepairOrder | None:
    goal = run.objective
    if goal is None or goal.cargo is None or goal.status != "active":
        return None
    return goal.cargo.repair


def current_order(world: Any, route: Any, destination: str) -> RepairOrder | None:
    if not route.blocked or route.route_type not in LAND_LINKS:
        return None
    if destination not in (route.from_site_id, route.to_site_id):
        return None
    change = latest_route_change(world, route.route_id)
    if change is not None and change.kind != "route_blocked":
        return None
    if change is not None:
        endpoints = {change.render_params.get(key) for key in ("from_location_id", "to_location_id")}
        if endpoints != {route.from_site_id, route.to_site_id}:
            return None
    return RepairOrder(route.route_id, destination, route.other_end(destination), change.record_id if change else None)


def recorded_closures(world: Any, site_id: str) -> list[RepairOrder]:
    """Work from the far end of each still-closed link with matching evidence at this site."""
    orders = []
    for route in sorted(world.get_routes_for_site(site_id), key=lambda edge: edge.route_id):
        destination = route.other_end(site_id)
        order = current_order(world, route, destination) if destination else None
        if order and order.closure_event_id:
            orders.append(order)
    return orders


def reported_closures(world: Any, site_id: str) -> Iterable[tuple[RepairOrder, Any]]:
    """The dated, public subset a traveller can consult before opening a cache."""
    for order in recorded_closures(world, site_id):
        event = world.get_event_by_id(order.closure_event_id) if order.closure_event_id else None
        if event and event.visibility == "public" and event.year > 0:
            yield order, event


def available_repairs(world: Any, destinations: Iterable[str]) -> list[RepairOrder]:
    reserved = {order.route_id for run in world.active_adventures if (order := assigned_repair(run))}
    return [request for site in sorted(destinations)
            for route in sorted(world.get_routes_for_site(site), key=lambda edge: edge.route_id)
            if route.route_id not in reserved and (request := current_order(world, route, site)) is not None]


def still_closed(world: Any, run: Any) -> bool:
    order = assigned_repair(run)
    if order is None:
        return False
    return any(route.route_id == order.route_id and current_order(world, route, run.destination) == order
               for route in world.get_routes_for_site(run.destination))


def abandon_stale_order(world: Any, run: Any) -> AdventureStepResult | None:
    """An intervening reopening cancels this order even if a new closure followed it."""
    order = assigned_repair(run)
    if order is None or world.repair_is_current or run.state in ("returning", "resolved"):
        return None
    run.objective.status, run.state, run.pending_choice = "failed", "returning", None
    key = "summary_local_repair_cancelled" if is_local_repair(run) else "summary_adventure_repair_cancelled"
    result = step_fact_result(
        run, "adventure_repair_cancelled", key,
        {"name": run.character_name, "destination": world.location_name(run.destination),
         "other": world.location_name(order.other_end), "repair": order.to_dict()},
        location_id=run.itinerary.current_site_id, severity=2,
    )
    run._record(result.facts[0].description, result.facts[0].description)
    return result
