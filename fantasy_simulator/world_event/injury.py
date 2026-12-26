"""Attribute harm to the right person and link critical episodes to their recorded cause."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..world import World
    from .models import WorldEventRecord


DEATH_KINDS = ("death", "adventure_death", "battle_fatal")


def death_subject(event: WorldEventRecord) -> str | None:
    """A fatal duel records its winner first. Never infer a victim from ambiguous evidence."""
    if event.kind == "battle_fatal":
        losers = event.secondary_actor_ids
        return losers[0] if len(losers) == 1 and losers[0] != event.primary_actor_id else None
    return event.primary_actor_id if event.kind in DEATH_KINDS else None


def injury_patient(event: WorldEventRecord) -> str | None:
    """The primary actor is the injured adventurer, but the winner of a battle."""
    if event.kind == "battle":
        return event.secondary_actor_ids[0] if event.secondary_actor_ids else None
    if event.kind in ("adventure_injured", "condition_worsened"):
        return event.primary_actor_id
    return None


def rescue_target(event: WorldEventRecord) -> str | None:
    """The named patient must also be recorded among the participants."""
    if event.kind != "adventure_rescued":
        return None
    target = event.render_params.get("target_id")
    return target if isinstance(target, str) and target in event.secondary_actor_ids else None


def rescue_pair(event: WorldEventRecord) -> tuple[str, str] | None:
    """Identify a rescue leader and patient. Never infer the patient from party order."""
    leader, patient = event.primary_actor_id, rescue_target(event)
    if not leader or patient is None or patient == leader:
        return None
    roles = event.render_params.get("participant_roles")
    if roles is not None and (
        not isinstance(roles, dict) or roles.get(leader) != "leader" or roles.get(patient) != "rescue_target"
    ):
        return None
    return leader, patient


def report_patient(event: WorldEventRecord) -> str | None:
    """Whose injury report does this event replace? Failed travel leaves the patient in place."""
    if event.kind == "adventure_rescued":
        target = event.render_params.get("target_id")
        return target if isinstance(target, str) else None
    if event.kind == "journey" and event.summary_key == "events.journey_no_destination.summary":
        return None
    if event.kind in ("injury_recovery", "dying_rescued", "journey"):
        return event.primary_actor_id
    return injury_patient(event)


def last_patient_events(world: Any, patient_ids: set[str]) -> dict[str, WorldEventRecord]:
    """A new injury, move or treatment supersedes every previous report, even on the same day."""
    pending = patient_ids.copy()
    latest = {}
    for event in reversed(world.event_records):
        if not pending:
            break
        patient = report_patient(event)
        if patient is not None and patient in pending:
            pending.remove(patient)
            latest[patient] = event
    return latest


def critical_cause_ids(world: World, patient_id: str) -> list[str]:
    """Only the most recent untreated transition can explain a death or recovery."""
    for event in reversed(world.event_records):
        if event.primary_actor_id != patient_id and patient_id not in event.secondary_actor_ids:
            continue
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
