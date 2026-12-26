"""Keep the acts behind eyewitness accounts while their correspondence survives."""

from __future__ import annotations

from typing import Any, Iterable, Iterator

from ..world_event.models import WorldEventRecord


def witness_acts(event: WorldEventRecord) -> Iterator[str]:
    """Identify who crossed a repair, led a rescue or was rescued, independently of the rest of the party."""
    if event.kind in ("adventure_repaired_crossing", "adventure_rescued") and event.primary_actor_id:
        yield event.primary_actor_id
    if event.kind == "adventure_rescued":
        target = event.render_params.get("target_id")
        if isinstance(target, str) and target in event.secondary_actor_ids:
            yield target


def rescue_pair(event: WorldEventRecord) -> tuple[str, str] | None:
    """Identify a rescue leader and patient. Never infer the patient from party order."""
    if event.kind != "adventure_rescued":
        return None
    actors = tuple(witness_acts(event))
    if len(actors) != 2 or actors[0] == actors[1]:
        return None
    leader, patient = actors
    roles = event.render_params.get("participant_roles")
    if roles is not None and (
        not isinstance(roles, dict) or roles.get(leader) != "leader" or roles.get(patient) != "rescue_target"
    ):
        return None
    return leader, patient


def reciprocal_rescues(
    records: Iterable[WorldEventRecord], actor_id: str,
) -> Iterator[tuple[WorldEventRecord, WorldEventRecord]]:
    """Link consecutive rescues of the same two people when their roles actually change."""
    previous: dict[str, WorldEventRecord] = {}
    for event in records:
        pair = rescue_pair(event)
        if not pair or actor_id not in pair:
            continue
        leader, patient = pair
        other = patient if actor_id == leader else leader
        prior = previous.get(other)
        previous[other] = event
        if prior and prior.primary_actor_id == patient and prior.absolute_day < event.absolute_day:
            yield prior, event


def witness_event_ids(world: Any) -> set[str]:
    records = getattr(world, "event_records", ())
    authors = {e.primary_actor_id for e in records if e.kind == "inscription_studied" and e.primary_actor_id}
    if not authors:
        return set()
    return {e.record_id for e in records if not authors.isdisjoint(witness_acts(e))}
