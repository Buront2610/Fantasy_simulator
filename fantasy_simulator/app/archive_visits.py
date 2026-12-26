"""Public copies remain where the reader wrote them. Visitors take the ordinary roads."""

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ..adventure import AdventureRun, generate_adventure_id
from ..adventure.archive import archive_reference
from ..adventure.archive_recovery import family_recovery, recover_original
from ..adventure.objective import AdventureObjective
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..character_model.life_stages import can_depart, can_participate
from ..i18n import tr
from ..world_event.api import WorldEventRecorderPort
from ..world_language.inscriptions import learned_words, reading_for
from ..simulation.adventure_transaction import restore_rng, restore_start_rng_on_failure, snapshot_rng
from ..simulation.adventure_travel import TransportEstimate, estimate_transport

if TYPE_CHECKING:
    from ..adventure.itinerary import TravelLeg
    from ..character import Character
    from ..world_event.models import WorldEventRecord
    from ..simulation.engine import Simulator


@dataclass(frozen=True)
class ArchiveVisit:
    note_id: str
    student_id: str
    origin: str
    destination: str
    words: tuple[str, ...]
    travel: TransportEstimate | None
    recovery_operation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "note_id": self.note_id, "student_id": self.student_id, "origin": self.origin,
            "destination": self.destination, "words": list(self.words),
            "travel": self.travel.to_dict() if self.travel else None,
            **({"recovery_operation": self.recovery_operation} if self.recovery_operation else {}),
        }


def archive_visits(sim: Simulator) -> list[ArchiveVisit]:
    """Group words on one page per visitor. Keep different witnesses and destinations distinct."""
    world = sim.world
    notes = world.get_events_by_kind("inscription_studied")
    if not notes or sim.get_pending_adventure_choices():
        return []
    visits = []
    network = capture_travel_network(world)
    for actor, origin in available_readers(sim):
        visits.extend(_for_student(sim, actor, origin, notes, network))
    return sorted(visits, key=lambda v: (v.travel.outbound if v.travel else 0, v.student_id, v.note_id))


def available_readers(sim: Simulator) -> Iterator[tuple[Character, str]]:
    world = sim.world
    for actor in world.characters:
        if (not actor.alive or actor.active_adventure_id or actor.injury_status != "none"
                or not can_participate(actor, world, "skill_training")):
            continue
        if origin := world.character_presence_location_id(actor):
            yield actor, origin


def _known_words(sim: Simulator, actor: Character, key: str) -> frozenset[str]:
    item = sim.world.assets.artifacts[key]
    reading = reading_for(sim.world, item, actor)
    return reading.words if reading else learned_words(sim.world, item, actor)


def travel_to_archive(
    sim: Simulator, actor: Character, origin: str, site: str, network: dict[str, tuple[TravelLeg, ...]],
) -> TransportEstimate | None:
    if sim.adventure_steps_per_year <= 0 or not can_depart(actor, sim.world, leader=True, purpose="study"):
        return None
    if not shortest_itinerary(network, origin, site) or not shortest_itinerary(network, site, origin):
        return None
    return estimate_transport(sim.world, actor, site, sim._adventure_interval(), purpose="study", network=network)


def _for_student(
    sim: Simulator, actor: Character, origin: str, notes: list[WorldEventRecord],
    network: dict[str, tuple[TravelLeg, ...]],
) -> list[ArchiveVisit]:
    seen: dict[tuple[str, str, str], set[str]] = {}
    offered_drops: set[str] = set()
    known: dict[str, frozenset[str]] = {}
    travel: dict[str, TransportEstimate | None] = {origin: None}
    world = sim.world
    visits = []
    for note in reversed(notes):
        site = note.location_id
        if not site or not note.primary_actor_id or note.primary_actor_id == actor.char_id:
            continue
        key = note.render_params["artifact_id"]
        if key not in known:
            known[key] = _known_words(sim, actor, key)
        used = seen.setdefault((site, key, note.primary_actor_id), set())
        words = tuple(sorted(set(note.render_params["words"]) - known[key] - used))
        drop = family_recovery(world, note, actor.char_id, sim.elapsed_days + 1)
        if not words and (not drop or drop in offered_drops):
            continue
        if site not in travel:
            travel[site] = travel_to_archive(sim, actor, origin, site, network)
        if site != origin and travel[site] is None:
            continue
        visit = ArchiveVisit(note.record_id, actor.char_id, origin, site, words, travel[site])
        if words:
            visits.append(visit)
        if drop:
            visits.append(replace(visit, recovery_operation=drop))
            offered_drops.add(drop)
        used.update(words)
    return visits


def consult_copy(sim: Simulator, visit: ArchiveVisit, word: str | None) -> AdventureRun | WorldEventRecord:
    """Spend the day here, or dispatch one visitor. A distant visit teaches nothing until arrival."""
    if visit not in archive_visits(sim) or (word not in visit.words if visit.words else word is not None):
        raise ValueError("Unavailable archive visit or word")
    if visit.travel:
        goal = AdventureObjective(purpose="study", evidence_event_id=visit.note_id, study_root=word,
                                  study_recovery=visit.recovery_operation)
        return start_study_trip(sim, visit.student_id, visit.origin, visit.destination, goal)
    world = sim.world
    student = world.get_character_by_id(visit.student_id)
    if student is None:
        raise ValueError("Missing student")
    source = world.get_event_by_id(visit.note_id)
    reference = archive_reference(source, word, visit.student_id, visit.recovery_operation)
    params = dict(reference, name=student.name, player_action=True, destination=world.location_name(visit.destination))
    ledger = None
    if visit.recovery_operation:
        ledger = deepcopy(world.assets)
        recover_original(ledger, params, visit.student_id, visit.destination, sim.elapsed_days + 1)
    key = "events.archive_consulted.summary" if word else "events.archive_revisited.summary"
    recorder = WorldEventRecorderPort(world)
    snapshot = recorder.snapshot(include_index=False)
    notifications = list(sim.pending_notifications)
    state = snapshot_rng(sim.id_rng)
    try:
        record = sim._record_world_event(
            tr(key, **params), kind="archive_consulted", location_id=visit.destination,
            primary_actor_id=visit.student_id, cause_event_ids=[visit.note_id], summary_key=key, render_params=params,
        )
        if ledger is not None:
            ledger.bind_event(params["asset_operations"], record.record_id)
            world.assets = ledger
    except Exception:
        recorder.restore(snapshot)
        restore_rng(sim.id_rng, state)
        sim.pending_notifications[:] = notifications
        raise
    sim.advance_until_decision(1)
    return record


@restore_start_rng_on_failure
def start_study_trip(
    sim: Simulator, reader_id: str, origin: str, destination: str, goal: AdventureObjective,
) -> AdventureRun:
    actor = sim.world.get_character_by_id(reader_id)
    site = sim.world.get_location_by_id(destination)
    if actor is None or site is None or sim.world.get_event_by_id(goal.evidence_event_id or "") is None:
        raise ValueError("Missing study participants, evidence or location")
    run = AdventureRun(actor.char_id, actor.name, origin, destination, sim.world.year,
                       adventure_id=generate_adventure_id(sim.id_rng), danger_level=site.danger,
                       objective=goal)
    sim._commit_adventure_start(run, [actor])
    return run
