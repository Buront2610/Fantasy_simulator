"""Follow the life of a named witness and check who can reach their copies today."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..character import Character
from ..character_model.kinship import build_kinship_index
from ..simulation import Simulator
from ..world_event.injury import death_subject
from ..world_event.models import WorldEventRecord
from ..world_history.witnesses import reciprocal_rescues, witness_acts
from ..world_history.repairs import repair_history
from .archive_visits import ArchiveVisit, archive_visits

MAX_FOLLOW_YEARS = 100


@dataclass(frozen=True)
class WriterHistory:
    writer: Character
    events: tuple[WorldEventRecord, ...]
    living_children: tuple[str, ...]
    visits: tuple[ArchiveVisit, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "writer_id": self.writer.char_id, "alive": self.writer.alive,
            "living_children": list(self.living_children), "record_ids": [e.record_id for e in self.events],
            "reciprocal_rescues": [
                {"earlier": earlier.record_id, "later": later.record_id}
                for earlier, later in reciprocal_rescues(self.events, self.writer.char_id)
            ],
            "visits": [v.to_dict() for v in self.visits],
        }


def writers(sim: Simulator) -> dict[str, Character]:
    """Preserve the order of first attestation, even when a writer has multiple notes."""
    keys = dict.fromkeys(n.primary_actor_id for n in sim.world.get_events_by_kind("inscription_studied"))
    return {k: actor for k in keys if k and (actor := sim.world.get_character_by_id(k))}


def _writer_events(
    sim: Simulator, writer_id: str, notes: set[str],
) -> tuple[WorldEventRecord, ...]:
    # A repair belongs here only if a surviving record shows this person crossed it.
    openings = {e.render_params.get("reopening_id") for e in sim.world.get_events_by_kind("adventure_repaired_crossing")
                if e.primary_actor_id == writer_id}
    work = {r.work.record_id for r in repair_history(sim.world) if r.reopening.record_id in openings}
    events = []
    for event in sim.world.event_records:
        if event.kind == "inscription_studied" and writer_id in event.secondary_actor_ids:
            events.append(event)
        elif event.record_id in notes or event.record_id in work:
            events.append(event)
        elif event.kind == "archive_consulted" and event.render_params.get("note_id") in notes:
            events.append(event)
        elif event.kind in ("marriage", "birth"):
            if writer_id in event.secondary_actor_ids or writer_id == event.primary_actor_id:
                events.append(event)
        elif death_subject(event) == writer_id or writer_id in witness_acts(event):
            events.append(event)
    return tuple(events)


def writer_history(sim: Simulator, writer_id: str) -> WriterHistory:
    writer = writers(sim).get(writer_id)
    if writer is None:
        raise ValueError("Unknown inscription writer")
    notes = {n.record_id for n in sim.world.get_events_by_kind("inscription_studied")
             if n.primary_actor_id == writer_id}
    kin = build_kinship_index(sim.world)
    children = tuple(k for k in kin.children.get(writer_id, ()) if k in kin.members and kin.members[k].alive)
    visits = [v for v in archive_visits(sim) if v.note_id in notes]
    visits.sort(key=lambda v: v.student_id not in children)
    return WriterHistory(writer, _writer_events(sim, writer_id, notes), children, tuple(visits))


def follow_writer(sim: Simulator, writer_id: str, max_years: int) -> int:
    """Run the ordinary unattended timeline, stopping on the actual day of death."""
    if type(max_years) is not int or not 1 <= max_years <= MAX_FOLLOW_YEARS:
        raise ValueError("Invalid year limit for following a writer")
    writer = writers(sim).get(writer_id)
    if writer is None or not writer.alive:
        raise ValueError("Expected a living inscription writer")
    if sim.get_pending_adventure_choices():
        raise ValueError("Resolve pending choices before following a writer")
    return sim._advance_window(
        max_years * sim.world.days_per_year, pause_on_choice=False, after_day=lambda: not writer.alive,
    )
