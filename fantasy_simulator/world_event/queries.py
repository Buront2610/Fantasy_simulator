"""Canonical event-history query helpers for the World aggregate."""

from __future__ import annotations

from typing import List

from .models import WorldEventRecord
from .index import EventHistoryIndex


def recent_record(records: list[WorldEventRecord], record_id: str) -> WorldEventRecord | None:
    """A write-side lookup, usually for a fact just appended to the history."""
    return next((r for r in reversed(records) if r.record_id == record_id), None)


def recent_records(records: list[WorldEventRecord], ids: list[str]) -> list[WorldEventRecord]:
    """Resolve a small batch in caller order without rebuilding all read indexes on every write."""
    pending = set(ids)
    if not pending:
        return []
    found = {}
    for record in reversed(records):
        if record.record_id in pending:
            found[record.record_id] = record
            pending.remove(record.record_id)
            if not pending:
                break
    return [found[key] for key in ids if key in found]


def events_by_location(
    event_index: EventHistoryIndex,
    event_records: List[WorldEventRecord],
    location_id: str,
) -> List[WorldEventRecord]:
    """Return all event records for a specific location."""
    return event_index.by_location_id(event_records, location_id)


def events_by_actor(
    event_index: EventHistoryIndex,
    event_records: List[WorldEventRecord],
    char_id: str,
) -> List[WorldEventRecord]:
    """Return all event records involving a specific character."""
    return event_index.by_actor_id(event_records, char_id)


def events_by_year(
    event_index: EventHistoryIndex,
    event_records: List[WorldEventRecord],
    year: int,
) -> List[WorldEventRecord]:
    """Return all event records for a specific year."""
    return event_index.by_year_value(event_records, year)


def events_by_month(
    event_index: EventHistoryIndex,
    event_records: List[WorldEventRecord],
    year: int,
    month: int,
) -> List[WorldEventRecord]:
    """Return all event records for a specific in-world month."""
    return event_index.by_month_value(event_records, year, month)


def events_by_kind(
    event_index: EventHistoryIndex,
    event_records: List[WorldEventRecord],
    kind: str,
) -> List[WorldEventRecord]:
    """Return all event records for a specific canonical event kind."""
    return event_index.by_kind_value(event_records, kind)


def event_by_id(
    event_index: EventHistoryIndex,
    event_records: List[WorldEventRecord],
    record_id: str,
) -> WorldEventRecord | None:
    """Return one event record by canonical record id."""
    return event_index.by_record_id(event_records, record_id)


def event_causes(
    event_index: EventHistoryIndex,
    event_records: List[WorldEventRecord],
    record_id: str,
) -> List[WorldEventRecord]:
    """Return direct cause records for one event, preserving stored cause order."""
    record = event_by_id(event_index, event_records, record_id)
    if record is None or not record.cause_event_ids:
        return []
    if len(record.cause_event_ids) == 1:
        cause = event_by_id(event_index, event_records, record.cause_event_ids[0])
        return [cause] if cause is not None else []
    event_index.ensure_current(event_records)
    return [event_index.by_id[key] for key in record.cause_event_ids if key in event_index.by_id]


def events_caused_by(
    event_records: List[WorldEventRecord],
    cause_event_id: str,
) -> List[WorldEventRecord]:
    """Return direct effect records that cite *cause_event_id*."""
    return [
        record for record in event_records
        if cause_event_id in record.cause_event_ids
    ]
