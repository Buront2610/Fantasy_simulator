"""Helpers for attaching direct cause links between world events."""

from __future__ import annotations

from typing import Any, Iterable, Sequence


def relation_source_event_ids(character: Any, other_id: str, tags: Iterable[str]) -> list[str]:
    """Return event IDs that established selected relation tags to *other_id*."""
    sources = getattr(character, "relation_tag_sources", {})
    if not isinstance(sources, dict):
        return []
    event_ids: list[str] = []
    for tag in tags:
        raw_values = sources.get(f"{other_id}:{tag}", [])
        if not isinstance(raw_values, list):
            continue
        event_ids.extend(value for value in raw_values if isinstance(value, str) and value)
    return list(dict.fromkeys(event_ids))


def latest_pair_event_ids(
    event_records: Sequence[Any],
    actor_ids: Iterable[str],
    kinds: Iterable[str],
    *,
    limit: int = 1,
) -> list[str]:
    """Return newest event IDs whose actors include all *actor_ids* and whose kind matches."""
    required_actor_ids = {actor_id for actor_id in actor_ids if actor_id}
    allowed_kinds = set(kinds)
    if not required_actor_ids or not allowed_kinds or limit <= 0:
        return []

    found: list[str] = []
    for record in reversed(event_records):
        if getattr(record, "kind", "") not in allowed_kinds:
            continue
        record_actor_ids = set(getattr(record, "secondary_actor_ids", []))
        primary_actor_id = getattr(record, "primary_actor_id", None)
        if isinstance(primary_actor_id, str) and primary_actor_id:
            record_actor_ids.add(primary_actor_id)
        if not required_actor_ids.issubset(record_actor_ids):
            continue
        record_id = getattr(record, "record_id", "")
        if isinstance(record_id, str) and record_id:
            found.append(record_id)
            if len(found) >= limit:
                break
    return found


def pair_cause_event_ids(
    world: Any,
    char1: Any,
    char2: Any,
    *,
    relation_tags: Iterable[str] = (),
    event_kinds: Iterable[str] = (),
    limit: int = 3,
) -> list[str]:
    """Choose first actor then second, each in requested tag priority order.

    Character retains the last three distinct sources per tag, oldest to newest.
    The newest matching pair events fill any free slots. Deduplicate and drop
    pruned IDs before applying the overall limit, never ordering by UUID.
    """
    if limit <= 0:
        return []
    tags = tuple(sorted(relation_tags)) if isinstance(relation_tags, (set, frozenset)) else tuple(relation_tags)
    event_ids: list[str] = []
    event_ids.extend(relation_source_event_ids(char1, char2.char_id, tags))
    event_ids.extend(relation_source_event_ids(char2, char1.char_id, tags))
    event_ids.extend(
        latest_pair_event_ids(
            getattr(world, "event_records", []),
            (char1.char_id, char2.char_id),
            event_kinds,
            limit=limit,
        )
    )
    event_records = getattr(world, "event_records", [])
    event_index = getattr(world, "_event_index", None)
    known_record_ids: set[str] = getattr(event_index, "record_ids", set())
    if len(known_record_ids) != len(event_records):
        known_record_ids = {
            record_id for record in event_records
            for record_id in [getattr(record, "record_id", "")]
            if isinstance(record_id, str) and record_id
        }
    return [
        event_id for event_id in dict.fromkeys(event_ids)
        if event_id in known_record_ids
    ][:limit]
