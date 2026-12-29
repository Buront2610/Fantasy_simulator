"""Two sentences sent by a stranded traveller. Keep their road signs and dialect as of that day."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import json
from typing import TYPE_CHECKING, Any

from ..chronicles.orthography import spell_names
from ..language.grammar_schema import UtteranceFrame
from ..language.lexeme import DeletedRoot
from ..language.naming import stable_seed

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from ..world_event.models import WorldEventRecord


_AT_ROAD = UtteranceFrame("at_road", "be", dict(theme="$person", place="road", place_gen="$sign", adposition="at"),
                          tense="present")
_ELSEWHERE = replace(_AT_ROAD, frame_key="away_from_road", polarity="negative")
_REQUIRED = {"be", "road", "at", "not"}


def _write(
    grammar: LanguageGrammar, event: WorldEventRecord, language: str, cursor: int,
    waiting: str, signs: dict[str, str],
) -> dict[str, Any]:
    # The order of the clauses is independent of the answer and of the UI's list of signs.
    name = event.render_params["name"]
    clauses = []
    spellings = {}
    for site in sorted(signs, key=lambda x: stable_seed("directions", event.record_id, x)):
        frame = _AT_ROAD if site == waiting else _ELSEWHERE
        utterance = grammar.utterance(language, frame, year=event.year, cursor=cursor,
                                      bindings={"person": name, "sign": signs[site]})
        written = spell_names(grammar, utterance)
        clauses.append(written.surface)
        spellings[site] = next(token.surface for token in written.tokens
                               if token.root_keys == ("name",) and token.underlying == (signs[site],))
    negative = grammar.lexeme(language, "not", year=event.year, cursor=cursor).surface
    note = dict(language=language, cursor=cursor, waiting=waiting, signs=signs, spellings=spellings,
                clauses=clauses, negative=negative)
    source = (event.record_id, event.year, event.month, event.day, event.absolute_day, event.primary_actor_id,
              event.location_id, event.render_params["adventure_id"], name, note)
    note["seal"] = sha256(json.dumps(source, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]
    return note


def _stranded(event: WorldEventRecord) -> bool:
    wait = event.render_params.get("wait_days")
    return (event.kind == "adventure_injured" and event.visibility == "public" and type(wait) is int and wait > 0
            and all(isinstance(value, str) and value for value in (
                event.render_params.get("adventure_id"), event.render_params.get("name"),
            )))


def attach_message(world: World, event: WorldEventRecord) -> WorldEventRecord:
    """After stranding, shelter at the entrance to the blocked road home if it is here."""
    if "distress" in event.render_params:
        raise ValueError("A distress message cannot be supplied in advance")
    if not _stranded(event) or not event.location_id or not event.primary_actor_id:
        return event
    mission = world.get_adventure_by_id(event.render_params.get("adventure_id", ""))
    actor = world.get_character_by_id(event.primary_actor_id)
    if not actor or not mission or mission.character_id != actor.char_id:
        return event
    roads = {other for edge in world.get_routes_for_site(event.location_id)
             if (other := edge.other_end(event.location_id)) is not None}
    home = mission.origin
    if len(roads) < 2 or home not in roads:
        return event
    grammar = world.language_engine.grammar_at(world.language_evolution_history)
    languages = [(n, key) for key, n in actor.known_languages.items() if n >= 35 and key in grammar.lexicon.languages]
    if not languages or not _REQUIRED <= grammar.lexicon.roots.keys():
        return event
    alternative = min(roads - {home}, key=lambda other: stable_seed("road", event.record_id, other))
    signs = {site: world.location_name(site) for site in sorted((home, alternative))}
    try:
        note = _write(grammar, event, max(languages)[1], len(world.language_evolution_history), home, signs)
    except DeletedRoot:
        return event
    if len(set(note["spellings"].values())) < 2:
        return event
    return replace(event, render_params={**event.render_params, "distress": note})


def verify_message(world: World, grammar: LanguageGrammar, event: WorldEventRecord) -> None:
    """The old place names, route closures and speakers' skills need not still be present."""
    note = event.render_params["distress"]
    if (not isinstance(note, dict) or not _stranded(event) or event.year > world.year
            or not event.primary_actor_id or not event.location_id or not world.get_location_by_id(event.location_id)):
        raise ValueError("Invalid distress message source")
    cursor, language = note.get("cursor"), note.get("language")
    signs, waiting = note.get("signs"), note.get("waiting")
    if type(cursor) is not int or not isinstance(language, str):
        raise ValueError("Invalid language stage for distress message")
    if (not isinstance(signs, dict)
            or len(signs) != 2 or not isinstance(waiting, str) or waiting not in signs or event.location_id in signs
            or not all(isinstance(s, str) and world.get_location_by_id(s) and isinstance(n, str) and n
                       for s, n in signs.items())):
        raise ValueError("Invalid distress message references")
    if note != _write(grammar, event, language, cursor, waiting, signs):
        raise ValueError("Distress message does not match the original report")
