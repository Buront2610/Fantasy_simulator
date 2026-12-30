"""Replay scholarship on save/load. No trust in a cached translation or a 'solved' flag."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ..language.loan_history import TEACHING
from ..world_event.injury import DEATH_KINDS, death_subject
from .archive import FIELD_KINDS, Archive, Key, citation
from .copyists import CopyTrips
from .decipher import analyse
from .recital import RECITAL, SUMMARY, check_recital
from .word_routes import Usage
from .fieldwork import dig_params, knowledge_discovery, sources, study_note, summary_key

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from ..world_event.models import WorldEventRecord


def _dated(event: WorldEventRecord) -> tuple[int, int, int]:
    return event.year, event.month, event.day


def _witness(world: World, archive: Archive, event: WorldEventRecord, note: dict[str, Any]) -> str:
    # Older field notes predate interviews. Replay first-hand claims with the recorded
    # researcher, never an id supplied by the claim or today's living roster.
    if "testimony" not in note:
        return ""
    if (event.kind != "tablet_studied" or not archive.desk_site or "clues" not in note
            or not event.primary_actor_id or event.render_params.get("player_action") is not True):
        raise ValueError("Missing witness or commission")
    if any(death_subject(death) == event.primary_actor_id and _dated(death) < _dated(event)
           for kind in DEATH_KINDS for death in world.get_events_by_kind(kind)):
        raise ValueError("Posthumous testimony")
    return event.primary_actor_id


def _verify_study(
    archive: Archive, key: Key, grammar: LanguageGrammar, event: WorldEventRecord, note: dict[str, Any],
    witness: str,
) -> dict[str, Any]:
    cursor, skills = note.get("cursor"), note.get("skills")
    history = grammar.history.history
    if type(cursor) is not int or not 0 <= cursor <= len(history):
        raise ValueError("Invalid study date")
    if ((cursor and history[cursor - 1].year > event.year)
            or (cursor < len(history) and history[cursor].year < event.year)):
        raise ValueError("Invalid language history for tablet reader")
    if not isinstance(skills, dict) or any(
        k not in grammar.lexicon.languages or type(v) is not int or not 35 <= v <= 100 for k, v in skills.items()
    ):
        raise ValueError("Invalid reader languages")
    # Pre-comparative field notes record only forms, and used the earlier recognition rule.
    reading = analyse(archive, key, grammar, skills, event.year, cursor, legacy="clues" not in note,
                      compare_texts="comparisons" in note, quote_loans=note.get("quote_loans") is True,
                      witness=witness)
    claim = study_note(archive, key, reading, skills, cursor, note.get("culture"), note.get("guess"))
    cited = sources(archive, key, claim)
    if not set(cited).issubset(event.cause_event_ids):
        raise ValueError("Missing tablet citation")
    if not claim["published"] and key.source_id in event.cause_event_ids:
        raise ValueError("Unpublished tablet cites its source")
    if knowledge_discovery(event):
        find = archive.finds[key]
        if (not knowledge_discovery(find) or note.get("culture") != find.render_params["chronicle"]["culture"]
                or any(not knowledge_discovery(step) for step in archive.notes[key])):
            raise ValueError("Invalid discovery research")
    return claim


def _receipt(world: World, event: WorldEventRecord) -> dict[str, Any]:
    note = event.render_params.get("chronicle")
    if (not isinstance(note, dict) or not isinstance(note.get("source_id"), str)
            or not isinstance(note.get("site_id"), str)
            or not event.location_id or not world.get_location_by_id(event.location_id)
            or event.visibility != "public" or event.year > world.year):
        raise ValueError("Invalid tablet receipt")
    return note


def _identity(
    world: World, event: WorldEventRecord, note: dict[str, Any], characters: bool,
) -> tuple[str, str | None]:
    if not event.primary_actor_id:
        raise ValueError("Missing actor")
    name, culture = event.render_params.get("name"), note.get("culture")
    if not isinstance(name, str) or not name.strip() or (culture is not None and not isinstance(culture, str)):
        raise ValueError("Missing reader identity")
    if characters:
        actor = world.get_character_by_id(event.primary_actor_id)
        if not actor or actor.culture_key != culture:
            raise ValueError("Missing reader or invalid community")
    return name, culture


def _check(
    world: World, archive: Archive, event: WorldEventRecord, grammar: LanguageGrammar, characters: bool,
    regional: bool,
) -> None:
    note = _receipt(world, event)
    key = Key(note["source_id"], note["site_id"])
    original = archive.originals.get(key)
    if (not original or not original.buried_long_enough(event.year)
            or event.render_params.get("layer") != original.event.year):
        raise ValueError("Missing or premature tablet")
    name, culture = _identity(world, event, note, characters)
    dig = note.get("action") == "dig"
    expected = "tablet_excavated" if dig else "tablet_studied"
    if event.kind != expected and not knowledge_discovery(event):
        raise ValueError("Unrelated field note")
    if dig:
        if key in archive.finds or key.site_id != event.location_id:
            raise ValueError("Duplicate or misplaced tablet find")
        if key.source_id in event.cause_event_ids:
            raise ValueError("Excavation cites a hidden source")
        if knowledge_discovery(event) and (not culture or culture == original.tablet.culture_key):
            raise ValueError("Invalid discovery community")
        claim = dig_params(original, name, culture)["chronicle"]
    else:
        desk = _local_view(archive, key, event) if regional else archive
        claim = _verify_study(desk, key, grammar, event, note, _witness(world, desk, event, note))
    if (json.dumps(claim, sort_keys=True) != json.dumps(note, sort_keys=True)
            or (event.kind == expected and event.summary_key != summary_key(claim))):
        raise ValueError("Inconsistent tablet evidence")


def _local_view(archive: Archive, key: Key, event: WorldEventRecord) -> Archive:
    return archive.at_desk(key, event.location_id or "", event.primary_actor_id or "",
                           commissioned=event.kind == "tablet_studied")


def _departure(
    event: WorldEventRecord, archive: Archive, starts: dict[str, WorldEventRecord],
) -> None:
    params = event.render_params
    run_id = params.get("adventure_id")
    source, site = params.get("excavation_id"), params.get("dig_site_id")
    if not isinstance(source, str) or not isinstance(site, str) or not isinstance(run_id, str):
        raise ValueError("Missing excavation departure identifiers")
    key = Key(source, site)
    original = archive.originals.get(key)
    if (not original or not original.buried_long_enough(event.year) or key in archive.finds
            or event.kind != "adventure_started" or event.summary_key != "events.excavation_departure.summary"
            or not run_id or run_id in starts or not event.primary_actor_id or not event.location_id
            or params.get("layer") != original.event.year or site == event.location_id):
        raise ValueError("Invalid excavation departure")
    starts[run_id] = event


def _arrival(event: WorldEventRecord, starts: dict[str, WorldEventRecord], found: set[str]) -> None:
    run_id = event.render_params.get("adventure_id")
    if run_id is None and event.render_params.get("player_action") is True:
        return
    if not isinstance(run_id, str):
        raise ValueError("Invalid expedition id")
    start = starts.get(run_id)
    if (not start or run_id in found or start.absolute_day >= event.absolute_day
            or event.primary_actor_id != start.primary_actor_id
            or citation(event) != Key(start.render_params["excavation_id"], start.render_params["dig_site_id"])):
        raise ValueError("Find has no matching expedition")
    found.add(run_id)


def _missions(
    world: World, archive: Archive, starts: dict[str, WorldEventRecord], found: set[str],
) -> None:
    for run in (*world.active_adventures, *world.completed_adventures):
        start, goal = starts.get(run.adventure_id), run.objective
        if not start and not (goal and goal.excavation_id):
            continue
        if (not goal or not start or not goal.excavation_id or not run.itinerary
                or start.render_params["excavation_id"] != goal.excavation_id
                or start.render_params["dig_site_id"] != run.destination or start.year != run.year_started
                or start.location_id != run.origin or start.primary_actor_id != run.character_id
                or run.member_ids != [run.character_id] or (goal.status == "completed") != (run.adventure_id in found)):
            raise ValueError("Excavation does not match departure or find")
        if goal.status == "active":
            key = Key(goal.excavation_id, run.destination)
            if key in archive.finds or key in archive.reserved or run not in world.active_adventures:
                raise ValueError("Duplicate or stale excavation")
            archive.reserved.add(key)


def _verify_lesson_access(archive: Archive, event: WorldEventRecord) -> None:
    data = event.render_params.get("lesson")
    volume = data.get("publication") if isinstance(data, dict) else None
    if not isinstance(volume, str):
        raise ValueError("Missing lesson publication")
    sources = archive.lesson_sources(volume, event.location_id or "", event.primary_actor_id or "")
    if not sources or tuple(event.cause_event_ids) != sources or any(
        _dated(archive.copies[delivery]) > _dated(event) for delivery in sources[1:]
    ):
        raise ValueError("Translation was not available to this teacher")


def _instruction(world: World, archive: Archive, event: WorldEventRecord, *, characters: bool) -> None:
    if event.kind == RECITAL or "recital" in event.render_params or event.summary_key == SUMMARY:
        check_recital(world, archive, event, characters=characters)
    if event.kind == TEACHING:
        _verify_lesson_access(archive, event)


def validate_research(
    world: World, grammar: LanguageGrammar | None, *, characters: bool, usage: Usage | None = None,
) -> None:
    usage = usage or Usage(world._setting_bundle.world_definition, world.language_evolution_history)
    regional = usage.definition.regional_annals
    archive = Archive(usage)
    trips = CopyTrips()
    seen: dict[str, WorldEventRecord] = {}
    starts: dict[str, WorldEventRecord] = {}
    found: set[str] = set()
    for event in world.event_records:
        _instruction(world, archive, event, characters=characters)
        if trips.observe(world, archive, event, characters=characters):
            seen[event.record_id] = event
        if "excavation_id" in event.render_params or event.summary_key == "events.excavation_departure.summary":
            _departure(event, archive, starts)
        if event.kind in FIELD_KINDS or "chronicle" in event.render_params:
            if not grammar:
                raise ValueError("Research needs a tablet")
            _check(world, archive, event, grammar, characters, regional)
            if any(_dated(seen[cause]) > _dated(event) for cause in event.cause_event_ids if cause in seen):
                raise ValueError("Tablet cites a future reading")
            if event.kind == "tablet_excavated":
                _arrival(event, starts, found)
            seen[event.record_id] = event
        archive.add(event)
    _missions(world, archive, starts, found)
    trips.verify_runs(world)
