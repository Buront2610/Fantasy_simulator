"""Keep the acts behind eyewitness accounts while their correspondence survives."""

from __future__ import annotations

from typing import Any, Iterable, Iterator

from ..world_event.injury import rescue_pair, rescue_target
from ..world_event.models import WorldEventRecord


def witness_acts(event: WorldEventRecord) -> Iterator[str]:
    """Identify who crossed a repair, led a rescue or was rescued, independently of the rest of the party."""
    if event.kind in ("adventure_repaired_crossing", "adventure_rescued") and event.primary_actor_id:
        yield event.primary_actor_id
    target = rescue_target(event)
    if target is not None:
        yield target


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
    authors, sources = set(), set()
    for entry in records:
        if entry.kind == "inscription_studied" and entry.primary_actor_id:
            authors.add(entry.primary_actor_id)
            # A study requires its exact sources even after the expedition has expired.
            # Emergency overflow, unlike annual compaction, may discard generic causes.
            sources.update(entry.cause_event_ids)
    if authors:
        sources.update(e.record_id for e in records if not authors.isdisjoint(witness_acts(e)))
    return sources
