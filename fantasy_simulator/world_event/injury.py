"""Attribute harm to the right person and link critical episodes to their recorded cause."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..world import World
    from .models import WorldEventRecord


def injury_patient(event: WorldEventRecord) -> str | None:
    """The primary actor is the injured adventurer, but the winner of a battle."""
    if event.kind == "battle":
        return event.secondary_actor_ids[0] if event.secondary_actor_ids else None
    if event.kind in ("adventure_injured", "condition_worsened"):
        return event.primary_actor_id
    return None


def critical_cause_ids(world: World, patient_id: str) -> list[str]:
    """Only the most recent untreated transition can explain a death or recovery."""
    for event in reversed(world.get_events_by_actor(patient_id)):
        params = event.render_params
        if event.kind == "adventure_rescued" and params.get("target_id") == patient_id:
            break
        if event.kind in ("dying_rescued", "injury_recovery") and event.primary_actor_id == patient_id:
            break
        if injury_patient(event) != patient_id:
            continue
        status = {"battle": "loser_injury_status", "condition_worsened": "status_key",
                  "adventure_injured": "injury_status"}[event.kind]
        if params.get(status) in ("dying", "injury_status_dying"):
            return [event.record_id]
        break
    return []
