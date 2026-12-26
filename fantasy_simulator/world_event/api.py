"""Structured event-history API methods mixed into ``World``."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import chain
from random import Random
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Protocol, Tuple

from .models import WorldEventRecord, generate_record_id
from .history import (
    latest_absolute_day_before_or_on as latest_event_absolute_day_before_or_on,
    record_world_event,
)
from .queries import (
    event_causes,
    event_by_id,
    events_caused_by,
    events_by_actor,
    events_by_kind,
    events_by_location,
    events_by_month,
    events_by_year,
)
from .state import apply_event_impact_to_location
from .record_updates import event_record_with_semantic_render_params
from ..world_core.indicators import clamp_state as _clamp_state

if TYPE_CHECKING:
    from ..character import Character
    from .index import EventHistoryIndex
    from ..world_location.state import LocationState


@dataclass(frozen=True)
class WorldChangeRecording:
    """Simulator-owned clock and separate, durable ID stream for a natural change."""

    id_rng: Random
    absolute_day: int
    calendar_key: str
    month: int = 1
    day: int = 1

    def prepare(self, record: WorldEventRecord) -> WorldEventRecord:
        # Stamp before writing the index, arcs, language, memories or rumors.
        return replace(
            record, record_id=generate_record_id(self.id_rng),
            absolute_day=self.absolute_day, calendar_key=self.calendar_key,
        )


class _HistoryOwner(Protocol):
    event_records: List[WorldEventRecord]
    _location_id_index: Dict[str, LocationState]
    grid: Dict[Tuple[int, int], LocationState]
    _event_index: EventHistoryIndex

    def record_event(self, record: WorldEventRecord) -> WorldEventRecord: ...


@dataclass(frozen=True)
class WorldEventRecorderSnapshot:
    """Snapshot of mutable event-history state used by transactional application services."""

    event_records: List[WorldEventRecord]
    recent_event_ids: Tuple[Tuple[LocationState, List[str]], ...]
    id_rng_state: tuple[Any, ...] | None = None


class WorldEventRecorderPort:
    """Explicit event recorder port for atomic world-change reducers."""

    def __init__(self, owner: _HistoryOwner, recording: WorldChangeRecording | None = None) -> None:
        self._owner = owner
        self._recording = recording

    def record(self, record: WorldEventRecord) -> WorldEventRecord:
        if self._recording is not None:
            record = self._recording.prepare(record)
        return self._owner.record_event(record)

    def snapshot(self, *, include_index: bool = True) -> WorldEventRecorderSnapshot:
        """Save authoritative history only. The old include_index flag is accepted for callers.

        Query tables derive from these same records. Rebuilding them on a failed write also
        works if a compatibility edit had invalidated them before the transaction began.
        """
        locations = chain(self._owner._location_id_index.values(), self._owner.grid.values())
        locations_by_identity = {id(location): location for location in locations}
        return WorldEventRecorderSnapshot(
            event_records=list(self._owner.event_records),
            recent_event_ids=tuple(
                (location, list(location.recent_event_ids))
                for location in locations_by_identity.values()
            ),
            id_rng_state=self._recording.id_rng.getstate() if self._recording is not None else None,
        )

    def restore(self, snapshot: WorldEventRecorderSnapshot) -> None:
        if self._recording is not None and snapshot.id_rng_state is not None:
            self._recording.id_rng.setstate(snapshot.id_rng_state)
        self._owner.event_records[:] = snapshot.event_records

        for location, recent_event_ids in snapshot.recent_event_ids:
            location.recent_event_ids = list(recent_event_ids)

        self._owner._event_index.reset(self._owner.event_records)


class WorldEventMixin:
    """Compatibility API surface for structured world events."""

    MAX_EVENT_LOG = 2000
    MAX_EVENT_RECORDS = 5000
    WATCHED_ACTOR_TAG_PREFIX: str

    if TYPE_CHECKING:
        event_records: List[WorldEventRecord]
        year: int
        _event_index: EventHistoryIndex
        _location_id_index: Dict[str, LocationState]
        grid: Dict[Tuple[int, int], LocationState]
        event_impact_rules: Dict[str, Dict[str, int]]

        def get_character_by_id(self, char_id: str) -> Optional[Character]: ...

    def latest_absolute_day_before_or_on(self, year: int, month: int) -> int:
        """Return the latest known absolute day on or before a given report period."""
        return latest_event_absolute_day_before_or_on(self.event_records, year=year, month=month)

    def record_event(self, record: WorldEventRecord) -> WorldEventRecord:
        """Store a structured event record in the canonical world history.

        Returns the canonical stored record (may be a normalized copy).
        """
        record = event_record_with_semantic_render_params(WorldEventRecord.from_dict(record.to_dict()))
        protected = None
        if len(self.event_records) >= self.MAX_EVENT_RECORDS:
            from ..world_history.retention import protected_event_ids
            protected = protected_event_ids(self)
            protected.update(record.cause_event_ids)
        stored_record = record_world_event(
            record=record,
            event_records=self.event_records,
            event_index=self._event_index,
            location_index=self._location_id_index,
            grid=self.grid,
            max_event_records=self.MAX_EVENT_RECORDS,
            protected_record_ids=protected,
            get_character_by_id=self.get_character_by_id,
            watched_actor_tag_prefix=self.WATCHED_ACTOR_TAG_PREFIX,
        )
        return stored_record

    def world_change_event_recorder(
        self, recording: WorldChangeRecording | None = None,
    ) -> WorldEventRecorderPort:
        """Return an explicit transactional recorder port for world-change reducers."""
        return WorldEventRecorderPort(self, recording)

    def apply_event_impact(self, kind: str, location_id: Optional[str]) -> List[Dict[str, Any]]:
        """Update location state quantities based on an event kind (design §5.5).

        Returns a list of impact dicts recording the state changes applied,
        each containing ``target_type``, ``target_id``, ``attribute``,
        ``old_value``, ``new_value``, and ``delta``.
        """
        return apply_event_impact_to_location(
            kind=kind,
            location_id=location_id,
            location_index=self._location_id_index,
            clamp_state=_clamp_state,
            impact_rules=self.event_impact_rules,
        )

    def get_events_by_location(self, location_id: str) -> List[WorldEventRecord]:
        """Return all event records for a specific location."""
        return events_by_location(self._event_index, self.event_records, location_id)

    def get_events_by_actor(self, char_id: str) -> List[WorldEventRecord]:
        """Return all event records involving a specific character."""
        return events_by_actor(self._event_index, self.event_records, char_id)

    def get_events_by_year(self, year: int) -> List[WorldEventRecord]:
        """Return all event records for a specific year."""
        return events_by_year(self._event_index, self.event_records, year)

    def get_events_by_month(self, year: int, month: int) -> List[WorldEventRecord]:
        """Return all event records for a specific in-world month."""
        return events_by_month(self._event_index, self.event_records, year, month)

    def get_events_by_kind(self, kind: str) -> List[WorldEventRecord]:
        """Return all event records for a specific canonical event kind."""
        return events_by_kind(self._event_index, self.event_records, kind)

    def get_event_by_id(self, record_id: str) -> WorldEventRecord | None:
        """Return one event record by canonical record id."""
        return event_by_id(self._event_index, self.event_records, record_id)

    def get_event_causes(self, record_id: str) -> List[WorldEventRecord]:
        """Return direct cause records for a canonical event."""
        return event_causes(self._event_index, self.event_records, record_id)

    def get_events_caused_by(self, cause_event_id: str) -> List[WorldEventRecord]:
        """Return direct effect records citing a canonical event id."""
        return events_caused_by(self.event_records, cause_event_id)
