"""World's event history, retention policy and read-only log."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple, cast

from ..chronicles.fieldwork import on_discovery
from ..chronicles.writing import contemporary_accounts
from ..world_event.api import WorldChangeRecording, WorldEventRecorderPort
from ..world_event.log_facade import event_log_view
from ..world_event.models import WorldEventRecord
from ..world_event.history import (
    latest_absolute_day_before_or_on as latest_event_absolute_day_before_or_on,
    record_world_event,
)
from ..world_event.queries import (
    event_causes,
    event_by_id,
    events_caused_by,
    events_by_actor,
    events_by_kind,
    events_by_location,
    events_by_month,
    events_by_year,
)
from ..world_event.record_updates import event_record_with_semantic_render_params
from ..world_language.directions import attach_message
from .retention import protected_event_ids

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World
    from ..world_event.index import EventHistoryIndex
    from ..world_location.state import LocationState


class WorldHistoryMixin:
    """Write and query the same canonical history, including the read-only player log."""

    MAX_EVENT_LOG = 2000
    MAX_EVENT_RECORDS = 5000
    WATCHED_ACTOR_TAG_PREFIX: str

    if TYPE_CHECKING:
        event_records: List[WorldEventRecord]
        year: int
        _event_index: EventHistoryIndex
        _location_id_index: Dict[str, LocationState]
        grid: Dict[Tuple[int, int], LocationState]

        def get_character_by_id(self, char_id: str) -> Optional[Character]: ...

    def latest_absolute_day_before_or_on(self, year: int, month: int) -> int:
        """Return the latest known absolute day on or before a given report period."""
        return latest_event_absolute_day_before_or_on(self.event_records, year=year, month=month)

    def record_event(self, record: WorldEventRecord) -> WorldEventRecord:
        """Store a structured event record in the canonical world history.

        Returns the canonical stored record (may be a normalized copy).
        """
        record = event_record_with_semantic_render_params(replace(record))
        record = on_discovery(cast("World", self), record)
        record = attach_message(cast("World", self), record)
        record = contemporary_accounts(cast("World", self), record)
        protected = None
        if len(self.event_records) >= self.MAX_EVENT_RECORDS:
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

    @property
    def event_log(self) -> Sequence[str]:
        """Read-only event log projected from canonical ``event_records``."""
        return event_log_view(self)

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
