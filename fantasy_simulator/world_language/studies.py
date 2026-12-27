"""A dated interpretation is a witness to the original, independent of later language changes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..adventure.archive import archive_reference, visit_source
from ..adventure.archive_recovery import validate_recovery
from ..assets.models import Artifact, AssetRef, identifier
from ..assets.roadwork import RepairOrder
from ..language.utterance import GlossedUtterance
from ..world_event.injury import death_subject, rescue_pair
from ..world_history.arrivals import journey_origin, recorded_approach
from .estates import validate_estate
from .inscriptions import FULL_TEXT_SCORE, WORD_SCORE, InscriptionReading, _reference

if TYPE_CHECKING:
    from ..world_event.models import WorldEventRecord


def saved_reading(note: WorldEventRecord) -> InscriptionReading:
    params = note.render_params
    text = GlossedUtterance.from_dict(params.get("original"))
    score = params.get("proficiency")
    words = params.get("words")
    if type(score) is not int or not 0 <= score <= 100:
        raise ValueError("Invalid reading proficiency")
    if not isinstance(words, list) or any(not isinstance(word, str) for word in words):
        raise ValueError("Invalid reading vocabulary")
    vocabulary = InscriptionReading(text, score).words
    if (words != sorted(set(words)) or not vocabulary.issuperset(words) or (words and score < WORD_SCORE)
            or (score >= FULL_TEXT_SCORE and set(words) != vocabulary)):
        raise ValueError("Reading is inconsistent with the inscription")
    return InscriptionReading(text, score, frozenset(words))


def _source(world: Any, note: WorldEventRecord, reading: InscriptionReading) -> tuple[Artifact, str | None]:
    params = note.render_params
    item = world.assets.artifacts.get(identifier(params.get("artifact_id"), "studied artifact"))
    key = identifier(params.get("custody_operation"), "study custody")
    if (item is None or item.kind != "lore_fragment" or key not in item.history
            or item.inscription_stage != _reference(reading.text) or item.inscription != reading.text.surface
            or item.inscription_language != reading.text.language_key or item.creation_year != reading.text.year):
        raise ValueError("Inscription study refers to a different source")
    custody = world.assets.operations.get(key, {})
    # A reader may have held this source more than once. A previous receipt
    # cannot establish possession after a handoff. Same-day order is not dated.
    subsequent = item.history[item.history.index(key) + 1:]
    if any(world.assets.operations[op].get("kind") == "artifact_move"
           and world.assets.operations[op]["tick"] < note.absolute_day for op in subsequent):
        raise ValueError("Inscription study cites expired custody")
    holder = _source_holder(note)
    if (custody.get("kind") != "artifact_move" or custody.get("artifact_id") != item.artifact_id
            or custody.get("new_holder") != AssetRef("character", holder).to_dict()
            or custody["tick"] > note.absolute_day):
        raise ValueError("Inscription study requires physical custody")
    return item, custody.get("event_id")


def _source_holder(note: WorldEventRecord) -> str:
    params = note.render_params
    reader = identifier(note.primary_actor_id, "reader")
    identifier(params.get("reader"), "reader name")
    if "site_name_at_study" in params:
        identifier(params["site_name_at_study"], "place name at study")
    if ("rescue_event_id" in params) != (note.summary_key == "study.rescue_lesson"):
        raise ValueError("Mismatched rescue lesson")
    if "rescue_event_id" in params:
        other = ("estate_event_id", "keeper_id", "estate_departure_id", "adventure_id", "arrival_id", "clue_root")
        if len(note.secondary_actor_ids) != 1 or params.get("survey") is not None or any(k in params for k in other):
            raise ValueError("A rescue lesson requires the rescuer's own original")
        return identifier(note.secondary_actor_ids[0], "rescuer")
    if "estate_event_id" in params:
        return identifier(params.get("keeper_id"), "deceased keeper")
    if any(k in params for k in ("keeper_id", "estate_departure_id", "adventure_id")):
        raise ValueError("Missing estate evidence")
    return reader


def survey_root(reading: InscriptionReading) -> str | None:
    """Recognizing the guard alone gives no lead about a road."""
    if reading.text.frame_key == "gate_closed":
        return "gate" if "gate" in reading.words else None
    if reading.text.frame_key != "road_closed":
        return None
    return next((word for word in ("road", "close", "old") if word in reading.words), None)


def _survey_evidence(
    world: Any, note: WorldEventRecord, reading: InscriptionReading, arrivals: dict[str, WorldEventRecord],
    source: WorldEventRecord | None,
) -> list[str]:
    params = note.render_params
    gate = reading.text.frame_key == "gate_closed" and params.get("survey") is not None
    if not gate and "approach_id" in params:
        raise ValueError("Unexpected approach outside a gate survey")
    if not gate and "clue_root" not in params and "arrival_id" not in params:
        return []  # historic road surveys only recorded the words and the closure
    root = survey_root(reading)
    if not params.get("survey") or not root or params.get("clue_root") != root:
        raise ValueError("Inscription survey requires an attested clue")
    if root == "road":
        if params.get("arrival_id") is not None:
            raise ValueError("Unexpected arrival for a direct road reading")
        return []
    return _arrival_evidence(world, note, arrivals, gate=gate, source=source)


def _arrival_evidence(
    world: Any, note: WorldEventRecord, arrivals: dict[str, WorldEventRecord], *, gate: bool,
    source: WorldEventRecord | None,
) -> list[str]:
    params = note.render_params
    key = identifier(params.get("arrival_id"), "survey arrival")
    arrival = arrivals.get(key)
    if (not arrival or arrival.location_id != note.location_id or arrival.primary_actor_id != note.primary_actor_id
            or arrival.absolute_day > note.absolute_day):
        raise ValueError("Inscription clue requires a previous arrival by the reader")
    # A survey on the first day after discovery delays this very expedition.
    # The same reader may subsequently return and inspect the gate on a different trip.
    if (gate and source and source.kind == "adventure_discovery" and note.absolute_day == source.absolute_day + 1
            and (arrival.kind != "adventure_arrived" or arrival.absolute_day > source.absolute_day
                 or arrival.render_params.get("adventure_id") != source.render_params.get("adventure_id"))):
        raise ValueError("Gate approach disagrees with the expedition that found the inscription")
    if gate or arrival.kind == "journey":
        approach = recorded_approach(arrival, world.event_records)
        if not approach or world.get_location_by_id(approach.origin) is None:
            raise ValueError("Missing approach location for inscription arrival")
        if params.get("approach_id") != approach.predecessor_id:
            raise ValueError("Inscription gate clue requires the reader's last approach")
        if approach.predecessor_id:
            return [key, approach.predecessor_id]
    return [key]


def _survey(note: WorldEventRecord, reading: InscriptionReading, item: Artifact,
            changes: dict[str, WorldEventRecord]) -> str | None:
    raw = note.render_params.get("survey")
    if raw is None:
        return None
    order = RepairOrder.from_dict(raw)
    change = changes.get(order.route_id)
    if (reading.text.frame_key not in ("road_closed", "gate_closed") or not reading.words or note.secondary_actor_ids
            or note.location_id != item.origin_site_id or order.other_end != item.origin_site_id
            or change is None or change.kind != "route_blocked" or change.record_id != order.closure_event_id
            or change.absolute_day > note.absolute_day):
        raise ValueError("Inscription survey requires a local, current closure")
    if reading.text.frame_key == "gate_closed" and (change.visibility != "public" or change.year <= 0):
        raise ValueError("Gate survey requires a dated public closure")
    endpoints = (change.render_params.get("from_location_id"), change.render_params.get("to_location_id"))
    if order.destination not in endpoints or order.other_end not in endpoints:
        raise ValueError("Inscription survey refers to another crossing")
    return change.record_id


def _validate_participants(world: Any, note: WorldEventRecord, reading: InscriptionReading, characters: bool) -> None:
    pupil = note.secondary_actor_ids
    if "taught_root" not in note.render_params or "survey" not in note.render_params:
        raise ValueError("Incomplete study record")
    if pupil:
        identifier(note.render_params.get("pupil"), "pupil name")
    word = note.render_params["taught_root"]
    if (len(pupil) > 1 or note.primary_actor_id in pupil or bool(pupil) != (word is not None)
            or (pupil and (not isinstance(word, str) or word not in reading.words))):
        raise ValueError("A lesson requires a distinct pupil and a recognized word")
    if characters and any(world.get_character_by_id(key) is None for key in [note.primary_actor_id, *pupil]):
        raise ValueError("Unknown participant in inscription study")
    if not note.location_id or world.get_location_by_id(note.location_id) is None:
        raise ValueError("Unknown study site")


def _access_evidence(note: WorldEventRecord, rescues: dict[tuple[str, str], WorldEventRecord]) -> list[str]:
    """Why could a reader handle a source in someone else's custody?"""
    params = note.render_params
    if "rescue_event_id" in params:
        key = identifier(params["rescue_event_id"], "rescue evidence")
        rescue = rescues.get((note.secondary_actor_ids[0], note.primary_actor_id or ""))
        if not rescue or rescue.record_id != key or rescue.absolute_day >= note.absolute_day:
            raise ValueError("Missing prior rescue by the holder of this original")
        return [key]
    if "estate_event_id" in params:
        return [params[k] for k in ("estate_event_id", "estate_departure_id") if k in params]
    return []


def validate_studies(world: Any, records: dict[str, WorldEventRecord], *, characters: bool) -> None:
    """Follow the report order. Neither today's holder nor today's road status proves a past claim."""
    changes: dict[str, WorldEventRecord] = {}
    last: dict[str, WorldEventRecord] = {}
    arrivals: dict[str, WorldEventRecord] = {}
    rescues: dict[tuple[str, str], WorldEventRecord] = {}
    for note in records.values():
        if note.kind == "adventure_rescued" and (pair := rescue_pair(note)):
            rescues[pair] = note
        if note.kind == "adventure_arrived" or journey_origin(note):
            arrivals[note.record_id] = note
        if (note.kind in ("route_blocked", "route_reopened")
                and isinstance(route_id := note.render_params.get("route_id"), str)):
            changes[route_id] = note
        if note.kind != "inscription_studied":
            continue
        reading = saved_reading(note)
        item, acquisition = _source(world, note, reading)
        _validate_participants(world, note, reading, characters)
        closure = _survey(note, reading, item, changes)
        previous = last.get(item.artifact_id)
        if previous and previous.absolute_day >= note.absolute_day:
            raise ValueError("Out of order inscription study")
        expected = [key for key in (acquisition, previous.record_id if previous else None, closure) if key]
        source = records.get(acquisition) if acquisition else None
        expected.extend(_survey_evidence(world, note, reading, arrivals, source))
        expected.extend(_access_evidence(note, rescues))
        if note.cause_event_ids != expected:
            raise ValueError("Inscription study disagrees with its evidence")
        last[item.artifact_id] = note
    _validate_visits(world, records, characters)


def _validate_visits(world: Any, records: dict[str, WorldEventRecord], characters: bool) -> None:
    starts: dict[str, WorldEventRecord] = {}
    finished: set[str] = set()
    notes: dict[str, WorldEventRecord] = {}
    learned: set[tuple[str, str, str]] = set()
    deaths: dict[str, WorldEventRecord] = {}
    deceased: set[str] = set()
    copies: set[tuple[str, str]] = set()
    for event in records.values():
        params = event.render_params
        if victim := death_subject(event):
            deaths[event.record_id] = event
            deceased.add(victim)
        _check_reader_history(event, deceased, copies)
        if event.kind == "adventure_started" and "archive" in params:
            key = identifier(params.get("adventure_id"), "study adventure")
            if not isinstance(params["archive"], dict) or key in starts:
                raise ValueError("Invalid archive departure")
            if "estate_event_id" in params["archive"]:
                validate_estate(world, event, params["archive"], deaths, characters)
            else:
                _validate_visit_evidence(world, event, params["archive"], notes, characters)
            starts[key] = event
        if event.kind == "inscription_studied":
            notes[event.record_id] = event
            _track_words(event, learned)
            if "estate_event_id" not in params:
                continue
            validate_estate(world, event, params, deaths, characters)
        elif event.kind == "archive_consulted":
            _validate_visit_evidence(world, event, params, notes, characters)
            _track_words(event, learned)
        else:
            continue
        if "adventure_id" in params:
            _match_departure(event, starts, finished)
    if characters:
        _validate_visit_state(world, starts, finished)


def _check_reader_history(
    event: WorldEventRecord, deceased: set[str], copies: set[tuple[str, str]],
) -> None:
    """Follow recorded order, so a reader who dies later can still leave a valid copy."""
    params = event.render_params
    if event.kind == "adventure_started" and isinstance(params.get("archive"), dict):
        params = params["archive"]
    elif event.kind not in ("inscription_studied", "archive_consulted"):
        return
    actor = identifier(event.primary_actor_id, "study participant")
    if actor in deceased or deceased.intersection(event.secondary_actor_ids):
        raise ValueError("Study participation after death")
    if "estate_event_id" in params:
        key = (actor, identifier(params.get("custody_operation"), "estate custody"))
        if key in copies:
            raise ValueError("Repeated estate reading")
        if event.kind == "inscription_studied":
            copies.add(key)


def _track_words(event: WorldEventRecord, learned: set[tuple[str, str, str]]) -> None:
    params = event.render_params
    if event.kind == "inscription_studied":
        learned.update((event.primary_actor_id or "", params["artifact_id"], word) for word in params["words"])
    if params["taught_root"] is not None:
        student = event.secondary_actor_ids[0] if event.kind == "inscription_studied" else event.primary_actor_id
        lesson = (student or "", params["artifact_id"], params["taught_root"])
        if lesson in learned:
            raise ValueError("Repeated archive lesson")
        learned.add(lesson)


def _match_departure(
    event: WorldEventRecord, starts: dict[str, WorldEventRecord], finished: set[str],
) -> None:
    params = event.render_params
    key = identifier(params["adventure_id"], "study adventure")
    start = starts.get(key)
    if (not start or key in finished or start.primary_actor_id != event.primary_actor_id
            or start.absolute_day >= event.absolute_day
            or params.get("recovery_operation") != start.render_params["archive"].get("recovery_operation")
            or any(params.get(k) != v for k, v in start.render_params["archive"].items())):
        raise ValueError("Reading has no matching study departure")
    if "estate_event_id" in params and start.record_id != params.get("estate_departure_id"):
        raise ValueError("Wrong estate departure")
    finished.add(key)


def _validate_visit_state(world: Any, starts: dict[str, WorldEventRecord], finished: set[str]) -> None:
    for run in [*world.active_adventures, *world.completed_adventures]:
        start = starts.get(run.adventure_id)
        evidence = visit_source(world, run)
        if not evidence and not start:
            continue
        if (not evidence or not start or start.render_params["archive"] != evidence
                or start.primary_actor_id != run.character_id or start.location_id != run.origin
                or (run.objective.status == "completed") != (run.adventure_id in finished)):
            raise ValueError("Inconsistent archive visit and reading")


def _validate_visit_evidence(
    world: Any, event: WorldEventRecord, params: dict[str, Any], notes: dict[str, WorldEventRecord], characters: bool,
) -> None:
    key = identifier(params.get("note_id"), "archive note")
    student = identifier(event.primary_actor_id, "student")
    note = notes.get(key)
    if (not note or key not in event.cause_event_ids or note.absolute_day >= event.absolute_day
            or event.secondary_actor_ids
            or ("adventure_id" not in event.render_params and event.cause_event_ids != [key])):
        raise ValueError("Missing earlier archive note")
    root = params.get("taught_root")
    reference = archive_reference(note, root, student, params.get("recovery_operation"))
    expected = "events.archive_consulted.summary" if root else "events.archive_revisited.summary"
    if ("taught_root" not in params or any(params.get(k) != v for k, v in reference.items())
            or (event.kind == "archive_consulted" and event.summary_key != expected)
            or (characters and world.get_character_by_id(student) is None)
            or (event.kind == "archive_consulted" and note.location_id != event.location_id)):
        raise ValueError("Wrong witness, student or archive")
    validate_recovery(world, event, params, note, characters)
