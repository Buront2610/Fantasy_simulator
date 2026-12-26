"""Event recording with ``world.event_records`` as the sole write model.

``world.event_records`` is the canonical structured store by policy.
All new read-paths should consume ``world.event_records`` exclusively.

``world.event_log`` and ``simulator.history`` survive only as compatibility
adapters projected from canonical records for legacy query paths. Save/load
keeps backward compatibility for older snapshots, but new snapshots persist
canonical records only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from ..world_event.api import WorldChangeRecording
from ..world_event.models import EventResult, WorldEventRecord, generate_record_id

if TYPE_CHECKING:
    from random import Random

    from ..world import World


class EventRecorderMixin:
    """Mixin providing event recording methods for the Simulator.

    Expected attributes on *self* (provided by ``engine.Simulator``):
    - ``world``: the World instance
    - ``current_month``: current in-world month (1–12)
    - ``current_day``: current in-world day (1–30)
    - ``elapsed_days``: absolute in-world days elapsed since simulation start
    - ``id_rng``: RNG for generating record IDs
    - ``pending_notifications``: list of records that passed notification threshold
    """

    # Severity scale: 1=minor, 2=notable, 3=significant, 4=major, 5=critical
    _SEVERITY_MAP: Dict[str, int] = {
        "death": 5, "battle_fatal": 5, "marriage": 4, "birth": 4,
        "discovery": 3, "battle": 3, "journey": 2,
        "meeting": 1, "aging": 1, "skill_training": 1,
        "romance": 2, "anniversary": 2, "immigration": 2,
        "condition_worsened": 3, "dying_rescued": 4,
        "relationship_reconciliation": 3, "relationship_conflict": 2,
        "relationship_mentorship": 3, "relationship_betrayal": 4,
        "relationship_comfort": 2,
        "relationship_value_alignment": 3, "relationship_value_clash": 3,
        "relationship_value_reconsidered": 3,
    }

    if TYPE_CHECKING:
        world: World
        current_month: int
        current_day: int
        elapsed_days: int
        id_rng: Random
        pending_notifications: List[WorldEventRecord]

        def should_notify(self, record: WorldEventRecord) -> bool: ...

    def _world_change_recording(self) -> WorldChangeRecording:
        """Use the same date and ID stream as ordinary events, without duplicating their impacts."""
        return WorldChangeRecording(
            id_rng=self.id_rng, absolute_day=self.elapsed_days + 1,
            calendar_key=self.world.calendar_definition.calendar_key,
            month=self.current_month, day=self.current_day,
        )

    def _ensure_event_record_id_available(self, record_id: str) -> None:
        self.world._event_index.ensure_record_ids_current(self.world.event_records)
        if record_id in self.world._event_index.record_ids:
            raise ValueError(f"Duplicate event record ID: {record_id!r}")

    def _record_world_event(
        self,
        description: str,
        *,
        kind: str,
        year: Optional[int] = None,
        month: Optional[int] = None,
        location_id: Optional[str] = None,
        primary_actor_id: Optional[str] = None,
        secondary_actor_ids: Optional[List[str]] = None,
        cause_event_ids: Optional[List[str]] = None,
        severity: int = 1,
        visibility: str = "public",
        summary_key: str = "",
        render_params: Optional[Dict[str, Any]] = None,
    ) -> WorldEventRecord:
        """Record a structured world event to canonical ``event_records``.

        Contract:
        - location impacts are computed before append so the canonical record
          is materially complete at storage time.
        - legacy ``event_log`` / ``history`` adapters are projected later from
          the stored canonical records.
        """
        effective_month = self.current_month if month is None else month
        effective_day = self.current_day
        canonical_location_id = (
            self.world.normalize_location_id(location_id)
            if location_id is not None
            else None
        )
        record = WorldEventRecord(
            record_id=generate_record_id(self.id_rng),
            kind=kind,
            year=self.world.year if year is None else year,
            month=effective_month,
            day=effective_day,
            absolute_day=self.elapsed_days + 1,
            location_id=canonical_location_id,
            primary_actor_id=primary_actor_id,
            secondary_actor_ids=[] if secondary_actor_ids is None else list(secondary_actor_ids),
            description=description,
            summary_key=summary_key,
            render_params={} if render_params is None else dict(render_params),
            severity=severity,
            visibility=visibility,
            calendar_key=self.world.calendar_definition.calendar_key,
            cause_event_ids=[] if cause_event_ids is None else list(cause_event_ids),
        )
        self._ensure_event_record_id_available(record.record_id)
        impacts = self.world.apply_event_impact(kind, canonical_location_id)
        if impacts:
            record.impacts = list(impacts)
        record = self.world.record_event(record)
        # Surface notable events to the UI layer via notification thresholds
        if self.should_notify(record):
            self.pending_notifications.append(record)
        return record

    def _link_relation_tag_source_from_record(self, result: EventResult, record_id: str) -> None:
        """Attach canonical WorldEventRecord IDs to relation tag sources."""
        updates = result.metadata.get("relation_tag_updates", [])
        for update in updates:
            source_id = update.get("source")
            target_id = update.get("target")
            tag = update.get("tag")
            if not source_id or not target_id or not tag:
                continue
            source_char = self.world.get_character_by_id(source_id)
            if source_char is None or not source_char.has_relation_tag(target_id, tag):
                continue
            source_char.add_relation_tag(target_id, tag, source_event_id=record_id)

    def _record_event(self, result: EventResult, location_id: Optional[str] = None) -> WorldEventRecord:
        """Mirror an EventResult into the canonical structured store."""
        severity = self._SEVERITY_MAP.get(result.event_type, 1)
        canonical_location_id = (
            self.world.normalize_location_id(location_id)
            if location_id is not None
            else None
        )
        record = WorldEventRecord.from_event_result(
            result,
            location_id=canonical_location_id,
            severity=severity,
            record_id=result.metadata.get("record_id"),
            rng=self.id_rng,
            month=self.current_month,
            day=self.current_day,
            absolute_day=self.elapsed_days + 1,
            calendar_key=self.world.calendar_definition.calendar_key,
        )
        self._ensure_event_record_id_available(record.record_id)
        impacts = self.world.apply_event_impact(result.event_type, canonical_location_id)
        if impacts:
            record.impacts = list(impacts)
        record = self.world.record_event(record)
        if self.should_notify(record):
            self.pending_notifications.append(record)
        self._link_relation_tag_source_from_record(result, record.record_id)
        return record
