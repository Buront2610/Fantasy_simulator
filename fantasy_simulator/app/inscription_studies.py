"""One morning at the source. Reading an existing note is always free."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ..adventure.roadwork import current_order
from ..assets.models import Artifact
from ..assets.roadwork import RepairOrder
from ..character import Character
from ..character_model.life_stages import can_participate
from ..i18n import tr
from ..world_language.inscriptions import InscriptionReading, ReadingSession
from ..world_language.studies import survey_root

if TYPE_CHECKING:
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

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id, "reader_id": self.reader_id, "site_id": self.site_id,
            "custody_operation": self.custody_operation, "surface": self.reading.text.surface,
            "proficiency": self.reading.proficiency, "words": sorted(self.reading.words),
            "survey": self.survey.to_dict() if self.survey else None,
            **({"clue_root": self.clue_root, "arrival_id": self.arrival_id} if self.survey else {}),
            "pupil_id": self.pupil_id, "taught_root": self.taught_root,
        }


def _present(world: World, actor: Character) -> str | None:
    if (not actor.alive or actor.injury_status in ("serious", "dying")
            or not can_participate(actor, world, "skill_training")):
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


def _surveys(world: World, item: Artifact, base: StudyOption, notes: list[WorldEventRecord]) -> list[StudyOption]:
    reader = world.get_character_by_id(base.reader_id)
    clue = survey_root(base.reading)
    if (not clue or reader is None or not can_participate(reader, world, "discovery")
            or base.site_id != item.origin_site_id):
        return []
    arrival = None
    if clue != "road":
        # A fragment such as "old" needs first-hand knowledge of the approach.
        arrival = next((e.record_id for e in reversed(world.get_events_by_actor(reader.char_id))
                        if e.kind == "adventure_arrived" and e.primary_actor_id == reader.char_id
                        and e.location_id == base.site_id), None)
        if arrival is None:
            return []
    checked = [note.render_params.get("survey") for note in notes]
    options = []
    for route in sorted(world.get_routes_for_site(base.site_id), key=lambda edge: edge.route_id):
        destination = route.other_end(base.site_id)
        order = current_order(world, route, destination) if destination else None
        if order and order.closure_event_id and order.to_dict() not in checked:
            options.append(replace(base, survey=order, clue_root=clue, arrival_id=arrival))
    return options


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
    return options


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
    proof = (acquisition, previous.record_id if previous else None, closure, option.arrival_id)
    causes = [key for key in proof if key]
    key = "study.surveyed" if option.survey else "study.taught" if pupil else "study.recorded"
    params = {
        "reader": reader.name, "pupil": pupil.name if pupil else "", "artifact_id": option.artifact_id,
        "custody_operation": option.custody_operation, "original": option.reading.text.to_dict(),
        "site_name_at_study": world.location_name(option.site_id),
        "words": sorted(option.reading.words), "proficiency": option.reading.proficiency,
        "survey": option.survey.to_dict() if option.survey else None, "taught_root": option.taught_root,
        "destination": world.location_name(option.survey.destination) if option.survey else "",
    }
    if option.survey:
        params.update(clue_root=option.clue_root, arrival_id=option.arrival_id)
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
    note = _write_note(sim, option, requested=True)
    sim.advance_until_decision(1)
    return note
