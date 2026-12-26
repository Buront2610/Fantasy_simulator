"""Keep the acts behind eyewitness accounts while their correspondence survives."""

from __future__ import annotations

from typing import Any, Iterator

from ..world_event.models import WorldEventRecord


def witness_acts(event: WorldEventRecord) -> Iterator[str]:
    """Identify who crossed a repair, led a rescue or was rescued, independently of the rest of the party."""
    if event.kind in ("adventure_repaired_crossing", "adventure_rescued") and event.primary_actor_id:
        yield event.primary_actor_id
    if event.kind == "adventure_rescued":
        target = event.render_params.get("target_id")
        if isinstance(target, str) and target in event.secondary_actor_ids:
            yield target


def witness_event_ids(world: Any) -> set[str]:
    records = getattr(world, "event_records", ())
    authors = {e.primary_actor_id for e in records if e.kind == "inscription_studied" and e.primary_actor_id}
    if not authors:
        return set()
    return {e.record_id for e in records if not authors.isdisjoint(witness_acts(e))}
