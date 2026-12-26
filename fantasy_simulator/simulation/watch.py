"""A viewer's bookmark and the next change to a journey they took part in."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..world_event.index import location_ids_for_record
from ..world_history.requests import player_action
from .relief import rescue_calls

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from .engine import Simulator


@dataclass(frozen=True)
class WatchTarget:
    kind: str
    target_id: str

    def validate(self, world: World) -> None:
        if not isinstance(self.target_id, str) or not self.target_id:
            raise ValueError("Invalid watch reference")
        if self.kind == "character" and world.get_character_by_id(self.target_id) is not None:
            return
        if self.kind == "location" and world.get_location_by_id(self.target_id) is not None:
            return
        raise ValueError("Unknown watch target")

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "target_id": self.target_id}

    @classmethod
    def from_dict(cls, payload: Any, world: World) -> WatchTarget:
        if not isinstance(payload, dict) or set(payload) != {"kind", "target_id"}:
            raise ValueError("Expected a character or location bookmark")
        target = cls(**payload)
        target.validate(world)
        return target

    def includes(self, world: World, event: WorldEventRecord) -> bool:
        if self.kind == "location":
            return self.target_id in location_ids_for_record(event)
        if self.target_id in (event.primary_actor_id, *event.secondary_actor_ids):
            return True
        if event.kind == "archive_consulted":
            note = world.get_event_by_id(event.render_params.get("note_id", ""))
            return note is not None and note.primary_actor_id == self.target_id
        return event.render_params.get("rescue_target_id") == self.target_id


def tracked_journeys(sim: Simulator) -> list[AdventureRun]:
    target = sim.watch_target
    journeys = []
    for run in sim.world.active_adventures:
        if run.objective and run.objective.purpose in ("transport", "study"):
            journeys.append(run)
        elif target and target.kind == "character" and target.target_id in run.member_ids:
            journeys.append(run)
        elif target and target.kind == "location" and target.target_id in (run.origin, run.destination):
            journeys.append(run)
        elif any((event := sim.world.get_event_by_id(key)) and player_action(event) for key in run.related_event_ids):
            journeys.append(run)
    return journeys


def journey_result(run: AdventureRun) -> dict[str, Any]:
    goal = run.objective
    return {
        "adventure_id": run.adventure_id, "leader_id": run.character_id, "state": run.state,
        "purpose": goal.purpose if goal else None, "objective": goal.status if goal else None,
        "outcome": run.outcome, "destination": run.destination,
        **({"sought_asset": goal.sought_asset} if goal and goal.sought_asset else {}),
    }


def watch_summary(sim: Simulator) -> dict[str, Any]:
    target = sim.watch_target
    records = sim.world.event_records
    action = next((e for e in reversed(records) if player_action(e)), None)
    latest = next((e for e in reversed(records) if target.includes(sim.world, e)), None) if target else None
    return {
        "target": target.to_dict() if target else None,
        "latest_event_id": latest.record_id if latest else None,
        "last_action_id": action.record_id if action else None,
        "journeys": [journey_result(run) for run in tracked_journeys(sim)],
    }


def _journey_state(run: AdventureRun) -> tuple[bool, str, bool]:
    """Ordinary waypoints and arrival do not interrupt the trip to its objective."""
    return (run.state == "returning", run.objective.status if run.objective else "",
            bool(run.itinerary and run.itinerary.waiting_for_route))


def _health(sim: Simulator, ids: set[str]) -> dict[str, tuple[bool, str, str | None]]:
    return {key: (actor.alive, actor.injury_status, actor.active_adventure_id)
            for key in ids if (actor := sim.world.get_character_by_id(key)) is not None}


def _new_events(sim: Simulator, after: str | None) -> list[WorldEventRecord]:
    records = []
    for record in reversed(sim.world.event_records):
        if record.record_id == after or record.absolute_day < sim.elapsed_days:
            break
        records.append(record)
    return records[::-1]


def _is_update(sim: Simulator, event: WorldEventRecord) -> bool:
    if event.kind == "adventure_repaired_crossing" and event.primary_actor_id != event.render_params.get("builder_id"):
        return True
    return sim.watch_target is not None and sim.watch_target.includes(sim.world, event)


def advance_until_watch(sim: Simulator, max_days: int) -> dict[str, Any]:
    """Stop once for new evidence. Only unresolved decisions can stop the clock at zero."""
    if type(max_days) is not int or max_days < 0:
        raise ValueError("Expected a non-negative day limit")
    runs = tracked_journeys(sim)
    baseline = {run.adventure_id: _journey_state(run) for run in runs}
    actors = {key for run in runs for key in run.member_ids}
    if sim.watch_target and sim.watch_target.kind == "character":
        actors.add(sim.watch_target.target_id)
    health = _health(sim, actors)
    waiting = {call.report_id: call.target_id for call in rescue_calls(sim)
               if call.blocked in ("no_route", "no_leader")}
    world = sim.world
    cursor = world.event_records[-1].record_id if world.event_records else None
    changed: list[str] = []
    updates: list[str] = []
    reasons: list[str] = []

    def after_day() -> bool:
        nonlocal cursor
        current = {run.adventure_id: _journey_state(run) for run in world.active_adventures}
        changed.extend(key for key, state in baseline.items() if current.get(key) != state)
        if changed:
            reasons.append("journey")
        if health != _health(sim, actors):
            reasons.append("character")
        events = _new_events(sim, cursor)
        if events and waiting:
            blocked = {call.report_id for call in rescue_calls(sim) if call.blocked}
            if waiting.keys() - blocked:
                reasons.append("rescue")
        for event in events:
            cursor = event.record_id
            report = event.kind == "route_reopened" or (
                event.primary_actor_id in waiting.values()
                and event.kind in ("injury_recovery", "dying_rescued", "journey", "death", "condition_worsened")
            )
            if (_is_update(sim, event) or event.render_params.get("adventure_id") in changed
                    or ("rescue" in reasons and report)):
                updates.append(event.record_id)
        if updates and not reasons:
            reasons.append("news")
        return bool(reasons)

    days = 0
    if not sim.get_pending_adventure_choices() and max_days:
        days = sim._advance_window(max_days, pause_on_choice=True, after_day=after_day)
    choices = sim.get_pending_adventure_choices()
    if choices:
        reasons.insert(0, "decision")
    results = [journey_result(run) for key in changed if (run := world.get_adventure_by_id(key)) is not None]
    return {"days_advanced": days, "reasons": reasons or ["limit"], "event_ids": updates,
            "changed_journeys": results, "choices": choices}
