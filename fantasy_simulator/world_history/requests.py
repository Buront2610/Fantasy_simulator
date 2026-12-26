"""Match an injury to a player's orders, even after the old expedition is archived."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..world_event.injury import injury_patient, last_patient_events

if TYPE_CHECKING:
    from ..world_event.models import WorldEventRecord


def player_action(event: WorldEventRecord) -> bool:
    """Automatic history generation must not displace a player's decision."""
    return (event.kind in {"adventure_choice", "adventure_started", "archive_consulted", "inscription_studied"}
            and (event.render_params.get("player_action") is True or event.render_params.get("delegated") is True))


def reported_orders(world: Any, injuries: list[WorldEventRecord]) -> dict[str, str]:
    """Only count a dispatch or explicit choice recorded before the injury on the same mission."""
    reports = {event.record_id: event.render_params.get("adventure_id") for event in injuries}
    if not reports:
        return {}
    orders: dict[str, str] = {}
    confirmed = {}
    for event in world.event_records:
        if event.record_id in reports:
            mission = reports[event.record_id]
            if isinstance(mission, str) and mission in orders:
                confirmed[event.record_id] = orders[mission]
        elif event.kind in ("adventure_started", "adventure_choice") and player_action(event):
            mission = event.render_params.get("adventure_id")
            if isinstance(mission, str) and mission:
                orders[mission] = event.record_id
    return confirmed


def live_report_ids(world: Any) -> set[str]:
    """Do not lose a live request or revive a superseded one during compaction."""
    patients = {actor.char_id for actor in getattr(world, "characters", [])
                if getattr(actor, "injury_status", None) in ("serious", "dying") and actor.alive}
    latest = last_patient_events(world, patients)
    reports = [event for key, event in latest.items() if injury_patient(event) == key]
    return {event.record_id for event in latest.values()} | set(reported_orders(world, reports).values())
