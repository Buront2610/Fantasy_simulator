"""A rescue can start at one end of a road named in the casualty's message."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .schedule import MAX_RESCUE_DAYS

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord


def search_days(interval: int) -> int:
    """Small enough to leave time for treatment even at the fastest pace."""
    return min(interval, MAX_RESCUE_DAYS) // 3


def check_exit(report: WorldEventRecord | None, site: object) -> None:
    if (not isinstance(site, str) or not report
            or site not in report.render_params.get("distress", {}).get("signs", {})):
        raise ValueError("Road is not named in the distress message")


def _receipt(report: WorldEventRecord, site: str, days: int) -> dict[str, Any]:
    check_exit(report, site)
    correct = site == report.render_params["distress"]["waiting"]
    return dict(report_id=report.record_id, first_exit_id=site, saved=days if correct else -days)


def road_search(world: World, run: Any) -> dict[str, Any] | None:
    """A clue about the old site no longer helps if the casualty has moved."""
    goal = run.objective
    if not goal or not goal.first_exit_id or goal.status != "active":
        return None
    report = world.get_event_by_id(goal.evidence_event_id)
    if not report or report.location_id != run.destination:
        return None
    return _receipt(report, goal.first_exit_id, search_days(run.schedule.interval_days))


def _check_dispatch(start: WorldEventRecord, records: dict[str, WorldEventRecord]) -> WorldEventRecord:
    params = start.render_params
    source = params.get("cause_event_id")
    report = records.get(source) if isinstance(source, str) else None
    days = params.get("search_days")
    if (start.kind != "adventure_started" or not isinstance(params.get("rescue_mission_id"), str)
            or params["rescue_mission_id"] != params.get("adventure_id") or params.get("player_action") is not True
            or not report or report.record_id not in start.cause_event_ids
            or report.primary_actor_id != params.get("rescue_target_id")
            or report.location_id != params.get("rescue_site_id")
            or type(days) is not int or not 1 <= days <= search_days(MAX_RESCUE_DAYS)):
        raise ValueError("Road search order does not match its injury report")
    check_exit(report, params.get("first_exit_id"))
    return report


def validate_road_searches(world: World, records: dict[str, WorldEventRecord]) -> None:
    """Check even old dispatches after their expeditions have left the roster."""
    orders: dict[str, tuple[WorldEventRecord, WorldEventRecord]] = {}
    for start in records.values():
        params = start.render_params
        if "first_exit_id" in params or "search_days" in params:
            report = _check_dispatch(start, records)
            key = params["rescue_mission_id"]
            if key in orders:
                raise ValueError("Duplicate road search order")
            orders[key] = start, report
    _check_objectives(world, orders)
    for event in records.values():
        if "road_search" in event.render_params or (orders and event.kind == "adventure_rescued"):
            _check_result(event, orders)


def _check_objectives(world: World, orders: dict[str, tuple[WorldEventRecord, WorldEventRecord]]) -> None:
    for run in (*world.active_adventures, *world.completed_adventures):
        goal = run.objective
        pair = orders.get(run.adventure_id)
        if pair or (goal and goal.first_exit_id):
            if (not pair or not goal or not run.schedule or pair[0].record_id not in run.related_event_ids
                    or pair[0].render_params["first_exit_id"] != goal.first_exit_id
                    or pair[0].render_params["search_days"] != search_days(run.schedule.interval_days)
                    or pair[1].record_id != goal.evidence_event_id or pair[1].primary_actor_id != goal.target_id):
                raise ValueError("Road search conflicts with the expedition")


def _check_result(
    event: WorldEventRecord, orders: dict[str, tuple[WorldEventRecord, WorldEventRecord]],
) -> None:
    params = event.render_params
    key = params.get("adventure_id")
    pair = orders.get(key) if isinstance(key, str) else None
    if not pair or event.location_id != pair[1].location_id:
        if "road_search" in params:
            raise ValueError("Road search has no matching dispatch at this site")
        return
    start, report = pair
    proof = params.get("road_search")
    order = start.render_params
    if (event.kind != "adventure_rescued" or report.record_id not in event.cause_event_ids
            or event.primary_actor_id != start.primary_actor_id or params.get("target_id") != report.primary_actor_id
            or not isinstance(proof, dict) or type(proof.get("saved")) is not int
            or proof != _receipt(report, order["first_exit_id"], order["search_days"])):
        raise ValueError("Rescue does not match the message and road search order")
