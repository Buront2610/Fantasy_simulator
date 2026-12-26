"""Transactional recording of canonical world events."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import chain
from random import Random
from typing import TYPE_CHECKING, Any, Dict, List, Protocol, Tuple

from .models import WorldEventRecord, generate_record_id

if TYPE_CHECKING:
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
