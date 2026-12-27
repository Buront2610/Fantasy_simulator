"""Canonical world-event state mutation helpers.

TD-3 responsibility split: isolate event-driven world state mutations from
``World`` orchestration.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Mapping, Optional, Protocol, Set

from .models import WorldEventRecord
from .index import RECENT_EVENT_LIMIT, location_ids_for_record, recent_ids_by_location
from .record_updates import (
    archive_pruned_causes,
    event_record_with_normalized_location_references,
    retained_history_ids,
)
from ..world_core.indicators import (
    DEFAULT_EVENT_IMPACT_RULES,
    clone_default_event_impact_rules as _clone_default_event_impact_rules,
    validate_event_impact_rules,
)


class SupportsEventIndex(Protocol):
    id: str
    safety: int
    mood: int
    danger: int
    traffic: int
    rumor_heat: int
    prosperity: int
    road_condition: int
    recent_event_ids: List[str]


def apply_event_impact_to_location(
    *,
    kind: str,
    location_id: Optional[str],
    location_index: Mapping[str, SupportsEventIndex],
    clamp_state: Callable[[int], int],
    impact_rules: Optional[Mapping[str, Mapping[str, int]]] = None,
) -> List[Dict[str, int | str]]:
    """Apply event impact rules to one location and return impact records."""
    impacts: List[Dict[str, int | str]] = []
    if location_id is None:
        return impacts

    location = location_index.get(location_id)
    if location is None:
        return impacts

    rules = DEFAULT_EVENT_IMPACT_RULES if impact_rules is None else impact_rules
    validate_event_impact_rules(rules)
    deltas = rules.get(kind, {})
    for attr, delta in deltas.items():
        old = getattr(location, attr)
        new_val = clamp_state(old + delta)
        setattr(location, attr, new_val)
        impacts.append({
            "target_type": "location",
            "target_id": location_id,
            "attribute": attr,
            "old_value": old,
            "new_value": new_val,
            "delta": new_val - old,
        })
    return impacts


def append_canonical_event_record(
    *,
    record: WorldEventRecord,
    event_records: List[WorldEventRecord],
    location_index: Mapping[str, SupportsEventIndex],
    grid: Mapping[object, SupportsEventIndex],
    max_event_records: int,
    existing_record_ids: Optional[Set[str]] = None,
    protected_record_ids: Optional[Set[str]] = None,
) -> WorldEventRecord:
    """Append an event record and maintain related per-location indexes.

    Contract:
    - Mutates ``event_records`` and location ``recent_event_ids`` in place.
    - If ``record.location_id`` is unknown, a normalized copy (``location_id=None``) is stored.

    Returns the canonical record instance actually stored in ``event_records``.
    """
    def normalize_location_id(location_id: str | None) -> str | None:
        if location_id is None:
            return None
        return location_id if location_id in location_index else None

    normalized_record = event_record_with_normalized_location_references(record, normalize_location_id)
    stored_record = record if normalized_record == record else normalized_record

    if existing_record_ids is not None:
        duplicate = stored_record.record_id in existing_record_ids
    else:
        duplicate = any(existing.record_id == stored_record.record_id for existing in event_records)
    if duplicate:
        raise ValueError(f"Duplicate event record ID: {stored_record.record_id!r}")

    event_records.append(stored_record)
    if existing_record_ids is not None:
        existing_record_ids.add(stored_record.record_id)

    for location_id in location_ids_for_record(stored_record):
        location = location_index.get(location_id)
        if location is None:
            continue
        location.recent_event_ids.append(stored_record.record_id)
        location.recent_event_ids = location.recent_event_ids[-RECENT_EVENT_LIMIT:]

    if len(event_records) <= max_event_records:
        return stored_record

    _trim_overflow(event_records, stored_record, max_event_records, protected_record_ids, existing_record_ids, grid)
    return stored_record


def _overflow_evictions(
    records: List[WorldEventRecord],
    protected: set[str],
    limit: int,
) -> set[str]:
    """Drop the oldest dispensable rows, respecting transitive source links."""
    if any(row.render_params.get("related_event_ids") for row in records):
        by_id = {row.record_id: row for row in records}
        return by_id.keys() - retained_history_ids(by_id, protected, reversed(records), limit)

    # Without source links, filling spare capacity newest first is equivalent
    # to finding the oldest excess rows. An append usually needs just one.
    excess = len(records) - limit
    evicted = set()
    for row in records:
        if row.record_id not in protected:
            evicted.add(row.record_id)
            if len(evicted) == excess:
                break
    return evicted


def _trim_overflow(
    event_records: List[WorldEventRecord],
    stored_record: WorldEventRecord,
    max_event_records: int,
    protected_record_ids: Optional[Set[str]],
    existing_record_ids: Optional[Set[str]],
    grid: Mapping[object, SupportsEventIndex],
) -> None:
    # A just-appended record may be bound to a ledger operation immediately
    # after this function returns. Prefer a soft overflow to losing a receipt.
    protected = (protected_record_ids or set()) | {stored_record.record_id}
    evicted = _overflow_evictions(event_records, protected, max_event_records)
    if not evicted:
        return
    event_records[:] = [archive_pruned_causes(item, evicted)
                        for item in event_records if item.record_id not in evicted]
    surviving_ids = {row.record_id for row in event_records}
    if existing_record_ids is not None:
        existing_record_ids.intersection_update(surviving_ids)
    # An older protected record can become visible again when a newer one is evicted.
    affected = {site.id: site for site in grid.values() if not evicted.isdisjoint(site.recent_event_ids)}
    for key, ids in recent_ids_by_location(event_records, affected).items():
        site = affected[key]
        # Compatibility callers can link an event on the live site alone. Keep
        # those links in report order until an explicit rebuild from records.
        linked = surviving_ids.intersection(site.recent_event_ids)
        if not linked.issubset(ids):
            linked.update(ids)
            ids = [row.record_id for row in event_records if row.record_id in linked][-RECENT_EVENT_LIMIT:]
        site.recent_event_ids = ids


def clone_default_event_impact_rules() -> Dict[str, Dict[str, int]]:
    """Compatibility wrapper around the shared rule-table owner."""
    return _clone_default_event_impact_rules()
