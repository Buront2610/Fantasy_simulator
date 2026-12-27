"""One morning at the source. Reading an existing note is always free."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ..adventure.roadwork import recorded_closures, reported_closures
from ..assets.models import Artifact
from ..assets.roadwork import RepairOrder
from ..character import Character
from ..character_model.life_stages import can_participate
from ..i18n import tr
from ..simulation.study_day import study_day
from ..world_event.injury import rescue_pair
from ..world_history.arrivals import recorded_approach
from ..world_language.inscriptions import InscriptionReading, ReadingSession
from ..world_language.studies import survey_root

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from ..simulation.engine import Simulator


@dataclass(frozen=True)
class StudyOption:
    artifact_id: str
    reader_id: str
    site_id: str
    custody_operation: str
    reading: InscriptionReading
    survey: RepairOrder | None = None
    pupil_id: str | None = None
    taught_root: str | None = None
    clue_root: str | None = None
    arrival_id: str | None = None
    departure_id: str | None = None
    rescue_event_id: str | None = None
    approach_id: str | None = None

    def clue_evidence(self) -> dict[str, Any]:
        if self.survey is None:
            return {}
        evidence = {"clue_root": self.clue_root, "arrival_id": self.arrival_id}
        if self.approach_id:
            evidence["approach_id"] = self.approach_id
        return evidence

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id, "reader_id": self.reader_id, "site_id": self.site_id,
            "custody_operation": self.custody_operation, "surface": self.reading.text.surface,
            "proficiency": self.reading.proficiency, "words": sorted(self.reading.words),
            "survey": self.survey.to_dict() if self.survey else None,
            **self.clue_evidence(),
            "pupil_id": self.pupil_id, "taught_root": self.taught_root,
            **({"rescue_event_id": self.rescue_event_id} if self.rescue_event_id else {}),
            **({"departure_id": self.departure_id, "delay_days": 1} if self.departure_id else {}),
        }


def _can_read(world: World, actor: Character) -> bool:
    return (actor.alive and actor.injury_status not in ("serious", "dying")
            and can_participate(actor, world, "skill_training"))


def _present(world: World, actor: Character) -> str | None:
    if not _can_read(world, actor):
        return None
    if actor.active_adventure_id:
        run = world.get_adventure_by_id(actor.active_adventure_id)
        if not run or not run.itinerary or not run.itinerary.waiting_for_route:
            return None
    return world.character_presence_location_id(actor)


def _at_source(
    world: World, item: Artifact, readings: ReadingSession, *, collecting: bool = False,
) -> StudyOption | None:
    if (item.custodian.kind != "character" or item.kind != "lore_fragment"
            or not item.inscription_stage or not item.history):
        return None
    reader = world.get_character_by_id(item.custodian.reference_id)
    if reader is None:
        return None
    site = world.character_presence_location_id(reader) if collecting else _present(world, reader)
    operation = world.assets.operations.get(item.history[-1], {})
    if not site or operation.get("kind") != "artifact_move":
        return None
    reading = readings.read(item, reader)
    return StudyOption(item.artifact_id, reader.char_id, site, item.history[-1], reading) if reading else None


def _lessons(world: World, item: Artifact, base: StudyOption, readings: ReadingSession) -> list[StudyOption]:
    teacher = world.get_character_by_id(base.reader_id)
    if not teacher or not base.reading.words:
        return []
    lessons = []
    for pupil in world.get_characters_at_location(base.site_id):
        if pupil.char_id == teacher.char_id or _present(world, pupil) != base.site_id:
            continue
        if not (pupil.has_relation_tag(base.reader_id, "parent") or teacher.has_relation_tag(pupil.char_id, "mentor")):
            continue
        prior = readings.read(item, pupil)
        if prior:
            for root in sorted(base.reading.words - prior.words):
                lessons.append(replace(base, pupil_id=pupil.char_id, taught_root=root))
    return lessons


def possible_rescue_words(world: World, patient: Character, leaders: set[str]) -> dict[str, int]:
    """Count distinct gaps on the leaders' own originals without giving anyone a lesson."""
    if not leaders or not can_participate(patient, world, "skill_training"):
        return {}
    readings = None
    gaps: dict[str, set[str]] = {}
    for item in world.assets.artifacts.values():
        key = item.custodian.reference_id
        if key not in leaders or item.custodian.kind != "character" or not item.inscription_stage:
            continue
        readings = readings or ReadingSession(world)
        holder = _at_source(world, item, readings)
        if holder and (other := readings.read(item, patient)):
            gaps.setdefault(key, set()).update(other.words - holder.reading.words)
    return {key: len(words) for key, words in gaps.items()}


def _rescue_lessons(
    world: World, item: Artifact, holder: StudyOption, readings: ReadingSession, patients: dict[str, str],
) -> list[StudyOption]:
    """The holder shows their own text to a former patient. Nothing changes hands."""
    pupil = world.get_character_by_id(holder.reader_id)
    if not pupil or pupil.active_adventure_id:
        return []
    lessons = []
    for key, record_id in patients.items():
        reader = world.get_character_by_id(key)
        if not reader or reader.active_adventure_id or _present(world, reader) != holder.site_id:
            continue
        interpretation = readings.read(item, reader)
        if not interpretation:
            continue
        for root in sorted(interpretation.words - holder.reading.words):
            lessons.append(replace(
                holder, reader_id=key, reading=interpretation, pupil_id=pupil.char_id, taught_root=root,
                rescue_event_id=record_id,
            ))
    return lessons


def _arrival_witness(world: World, base: StudyOption, clue: str) -> StudyOption | None:
    history = world.get_events_by_actor(base.reader_id)
    for event in reversed(history):
        if event.location_id != base.site_id or event.primary_actor_id != base.reader_id:
            continue
        if base.departure_id and event.render_params.get("adventure_id") != base.departure_id:
            continue
        approach = recorded_approach(event, history)
        if approach and world.get_location_by_id(approach.origin) is not None:
            return replace(base, arrival_id=event.record_id,
                           approach_id=approach.predecessor_id if clue == "gate" else None)
    return None


def _surveys(world: World, item: Artifact, base: StudyOption, notes: list[WorldEventRecord]) -> list[StudyOption]:
    reader = world.get_character_by_id(base.reader_id)
    clue = survey_root(base.reading)
    if (not clue or reader is None or not can_participate(reader, world, "discovery")
            or base.site_id != item.origin_site_id):
        return []
    if clue != "road":
        witness = _arrival_witness(world, base, clue)
        if witness is None:
            return []
        base = witness
    checked = [note.render_params.get("survey") for note in notes]
    orders = ([order for order, _ in reported_closures(world, base.site_id)]
              if clue == "gate" else recorded_closures(world, base.site_id))
    return [replace(base, survey=order, clue_root=clue) for order in orders if order.to_dict() not in checked]


def _can_delay(run: AdventureRun, today: int) -> bool:
    """The owner may still cancel today's first return leg, never a leg already travelled."""
    trip = run.itinerary
    return (run.state == "returning" and run.objective is not None and run.objective.sought_asset == "lore_fragment"
            and trip is not None and trip.active_leg is not None and trip.departure_tick == today
            and trip.current_site_id == run.destination and trip.visited_destination
            and run.schedule is not None and run.schedule.limit_at(today + 1, len(run.member_ids)) is None)


def _new_find(sim: Simulator, run: AdventureRun) -> tuple[Artifact, Character] | None:
    if not _can_delay(run, sim.elapsed_days):
        return None
    world = sim.world
    item = world.assets.artifacts.get(f"artifact:{run.destination}:lore")
    if (not item or not item.history or item.custodian.kind != "character"
            or item.custodian.reference_id != run.character_id or item.origin_site_id != run.destination):
        return None
    receipt = world.assets.operations[item.history[-1]]
    if (receipt.get("reason") != "discovered" or receipt.get("tick") != sim.elapsed_days
            or receipt.get("event_id") not in run.related_event_ids):
        return None
    actor = world.get_character_by_id(run.character_id)
    if actor is None or actor.active_adventure_id != run.adventure_id or not _can_read(world, actor):
        return None
    return item, actor


def departure_surveys(sim: Simulator, readings: ReadingSession | None = None) -> list[StudyOption]:
    """Only field checks require delaying departure. Ordinary transcription can wait until home."""
    if sim.adventure_steps_per_year <= 0 or sim.get_pending_adventure_choices():
        return []
    world = sim.world
    options = []
    for run in world.active_adventures:
        found = _new_find(sim, run)
        if found is None:
            continue
        item, actor = found
        readings = readings or ReadingSession(world)
        reading = readings.read(item, actor)
        if reading:
            base = StudyOption(item.artifact_id, run.character_id, run.destination, item.history[-1], reading,
                               departure_id=run.adventure_id)
            notes = [note for note in readings.notes if note.render_params["artifact_id"] == base.artifact_id]
            options.extend(_surveys(world, item, base, notes))
    return options


def rescue_lessons(sim: Simulator, readings: ReadingSession | None = None) -> list[StudyOption]:
    """Only participants in a recorded rescue can offer to read a rescuer's text."""
    if sim.get_pending_adventure_choices():
        return []
    world = sim.world
    lessons = []
    patients: dict[str, dict[str, str]] = {}
    for event in world.get_events_by_kind("adventure_rescued"):
        if event.absolute_day <= sim.elapsed_days and (pair := rescue_pair(event)):
            patients.setdefault(pair[0], {})[pair[1]] = event.record_id
    if not patients:
        return []
    for _, item in sorted(world.assets.artifacts.items()):
        candidates = patients.get(item.custodian.reference_id)
        if not candidates or item.custodian.kind != "character":
            continue
        readings = readings or ReadingSession(world)
        if base := _at_source(world, item, readings):
            lessons.extend(_rescue_lessons(world, item, base, readings, candidates))
    return lessons


def study_options(sim: Simulator) -> list[StudyOption]:
    if sim.get_pending_adventure_choices():
        return []
    world = sim.world
    options = []
    readings = ReadingSession(world)
    for key, item in sorted(world.assets.artifacts.items()):
        base = _at_source(world, item, readings)
        if base is None:
            continue
        notes = [note for note in readings.notes if note.render_params["artifact_id"] == key]
        if not any(
            n.year == world.year and n.primary_actor_id == base.reader_id
            and n.render_params["proficiency"] == base.reading.proficiency
            and n.render_params["words"] == sorted(base.reading.words) for n in notes
        ):
            options.append(base)
        options.extend(_lessons(world, item, base, readings))
        options.extend(_surveys(world, item, base, notes))
    return options + departure_surveys(sim, readings) + rescue_lessons(sim, readings)


def _write_note(sim: Simulator, option: StudyOption, *, requested: bool = False) -> WorldEventRecord:
    world = sim.world
    reader = world.get_character_by_id(option.reader_id)
    pupil = world.get_character_by_id(option.pupil_id) if option.pupil_id else None
    if reader is None or (option.pupil_id and pupil is None):
        raise ValueError("Missing inscription reader or pupil")
    previous = next((n for n in reversed(world.get_events_by_kind("inscription_studied"))
                     if n.render_params["artifact_id"] == option.artifact_id), None)
    acquisition = world.assets.operations[option.custody_operation].get("event_id")
    closure = option.survey.closure_event_id if option.survey else None
    proof = (acquisition, previous.record_id if previous else None, closure,
             option.arrival_id, option.approach_id, option.rescue_event_id)
    causes = [key for key in proof if key]
    key = "study.surveyed" if option.survey else "study.taught" if pupil else "study.recorded"
    params = {
        "reader": reader.name, "pupil": pupil.name if pupil else "", "artifact_id": option.artifact_id,
        "custody_operation": option.custody_operation, "original": option.reading.text.to_dict(),
        "site_name_at_study": world.location_name(option.site_id),
        "words": sorted(option.reading.words), "proficiency": option.reading.proficiency,
        "survey": option.survey.to_dict() if option.survey else None, "taught_root": option.taught_root,
        "destination": world.location_name(option.survey.destination) if option.survey else "",
        **option.clue_evidence(),
    }
    if option.rescue_event_id:
        key = "study.rescue_lesson"
        params["rescue_event_id"] = option.rescue_event_id
    if requested:
        params["player_action"] = True
    return sim._record_world_event(
        tr(key, **params), kind="inscription_studied", location_id=option.site_id,
        primary_actor_id=option.reader_id, secondary_actor_ids=[pupil.char_id] if pupil else [],
        cause_event_ids=causes, summary_key=key, render_params=params,
    )


def _copy_on_arrival(sim: Simulator, item: Artifact) -> None:
    """For the couriers' first letters, on the day already spent collecting the document."""
    option = _at_source(sim.world, item, ReadingSession(sim.world), collecting=True)
    if (option is None or option.site_id != item.origin_site_id
            or sim.world.assets.operations[option.custody_operation]["tick"] != sim.elapsed_days):
        raise ValueError("Missing source at the archive")
    _write_note(sim, option)


def study_inscription(sim: Simulator, option: StudyOption) -> WorldEventRecord:
    """Recheck actual custody, physical presence, knowledge and the particular closure before acting."""
    if option not in study_options(sim):
        raise ValueError("Inscription study is no longer available")
    run = sim.world.get_adventure_by_id(option.departure_id) if option.departure_id else None
    with study_day(sim):
        note = _write_note(sim, option, requested=True)
        if run and run.itinerary and run.schedule:
            # Spend the day here. The usual travel step charges provisions and replans against tomorrow's roads.
            trip = run.itinerary
            trip.active_leg = None
            trip.remaining_legs = []
            trip.departure_tick = trip.arrival_tick = None
            run.schedule.next_step_tick = sim.elapsed_days + 1
    return note
