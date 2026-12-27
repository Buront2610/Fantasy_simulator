"""Derived indexes for canonical world event records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Sequence, Set, Tuple

from .models import LOCATION_TAG_PREFIX, WorldEventRecord


def location_ids_for_record(record: WorldEventRecord) -> List[str]:
    """Return all location ids directly attached to a record."""
    location_ids: List[str] = []

    def add_location_id(value: Any) -> None:
        if isinstance(value, str) and value and value not in location_ids:
            location_ids.append(value)

    add_location_id(record.location_id)
    for tag in record.tags:
        if tag.startswith(LOCATION_TAG_PREFIX):
            add_location_id(tag[len(LOCATION_TAG_PREFIX):])

    for key in ("location_id", "from_location_id", "to_location_id"):
        add_location_id(record.render_params.get(key))

    endpoint_location_ids = record.render_params.get("endpoint_location_ids")
    if isinstance(endpoint_location_ids, list):
        for location_id in endpoint_location_ids:
            add_location_id(location_id)

    for impact in record.impacts:
        if impact.get("target_type") == "location":
            add_location_id(impact.get("target_id"))

    return location_ids


RECENT_EVENT_LIMIT = 12


def recent_ids_by_location(
    records: Sequence[WorldEventRecord], location_ids: Iterable[str], limit: int = RECENT_EVENT_LIMIT,
) -> dict[str, list[str]]:
    """Return the tail of each requested site's surviving records in report order."""
    result: dict[str, list[str]] = {key: [] for key in location_ids}
    pending = set(result)
    for record in reversed(records):
        if not pending:
            break
        for key in location_ids_for_record(record):
            if key in pending:
                result[key].append(record.record_id)
                if len(result[key]) == limit:
                    pending.remove(key)
    for ids in result.values():
        ids.reverse()
    return result


def _event_signature(records: List[WorldEventRecord]) -> Tuple[Tuple[int, str], ...]:
    # The only cached lookup is by ID. Either an ID edit or an object replacement invalidates it.
    return tuple((id(record), record.record_id) for record in records)


@dataclass
class EventHistoryIndex:
    """Guard canonical appends and index IDs for queries with several references.

    The list and its rows can be edited directly, even inside tags or impacts. Validating
    five secondary tables on every read cost more than scanning the requested field.
    Single queries read the live rows in history order and return a fresh list.
    """

    signature: Tuple[Tuple[int, str], ...] = ()
    record_ids: Set[str] = field(default_factory=set)
    by_id: Dict[str, WorldEventRecord] = field(default_factory=dict)

    def invalidate(self) -> None:
        self.signature = ()
        self.by_id.clear()

    def reset(self, records: List[WorldEventRecord]) -> None:
        """Restore duplicate detection immediately. The next batch query builds its lookup."""
        self.invalidate()
        self.ensure_record_ids_current(records)

    def ensure_record_ids_current(self, records: List[WorldEventRecord]) -> None:
        """Check even equal-length compatibility edits before the next append."""
        record_ids = {record.record_id for record in records}
        if len(record_ids) != len(records):
            raise ValueError("Duplicate event record ID in existing history")
        if record_ids != self.record_ids:
            self.record_ids = record_ids
            self.invalidate()

    def ensure_current(self, records: List[WorldEventRecord]) -> None:
        """Materialize a lookup once for a batch of IDs, including empty histories."""
        signature = _event_signature(records)
        if signature == self.signature and len(self.record_ids) == len(records):
            return
        by_id = {record.record_id: record for record in records}
        if len(by_id) != len(records):
            raise ValueError("Duplicate event record ID in existing history")
        self.record_ids = set(by_id)
        self.by_id = by_id
        self.signature = signature

    def by_location_id(self, records: List[WorldEventRecord], location_id: str) -> List[WorldEventRecord]:
        return [record for record in records if location_id in location_ids_for_record(record)]

    def by_actor_id(self, records: List[WorldEventRecord], actor_id: str) -> List[WorldEventRecord]:
        return [
            record for record in records
            if (actor_id and record.primary_actor_id == actor_id) or actor_id in record.secondary_actor_ids
        ]

    def by_year_value(self, records: List[WorldEventRecord], year: int) -> List[WorldEventRecord]:
        return [record for record in records if record.year == year]

    def by_month_value(self, records: List[WorldEventRecord], year: int, month: int) -> List[WorldEventRecord]:
        return [record for record in records if record.year == year and record.month == month]

    def by_kind_value(self, records: List[WorldEventRecord], kind: str) -> List[WorldEventRecord]:
        return [record for record in records if record.kind == kind]

    def by_record_id(self, records: List[WorldEventRecord], record_id: str) -> WorldEventRecord | None:
        return next((record for record in reversed(records) if record.record_id == record_id), None)
