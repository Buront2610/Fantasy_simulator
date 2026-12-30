"""Make findings and scholarly claims reproducible from the history before each claim."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .archive import BURIAL_YEARS, Archive, Key, Original
from .decipher import Reading, analyse
from .grammar import scribal_grammar

if TYPE_CHECKING:
    from ..character import Character
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from ..world_event.models import WorldEventRecord


def provenance(original: Original, culture: str | None) -> dict[str, Any]:
    return {"source_id": original.event.record_id, "site_id": original.tablet.site_id,
            "seal": original.tablet.seal, "culture": culture}


def dig_params(original: Original, name: str, culture: str | None) -> dict[str, Any]:
    receipt = {"action": "dig", **provenance(original, culture)}
    return {"name": name, "layer": original.event.year, "chronicle": receipt}


def prepare(
    world: World, archive: Archive, key: Key, actor: Character, *, grammar: LanguageGrammar | None = None,
    commissioned: bool = True,
) -> tuple[Reading, dict[str, int], int]:
    grammar = grammar or scribal_grammar(world)
    skills = {k: v for k, v in actor.known_languages.items() if k in grammar.lexicon.languages and v >= 35}
    cursor = len(world.language_evolution_history)
    if world._setting_bundle.world_definition.regional_annals:
        site = world.character_presence_location_id(actor)
        if not site:
            raise ValueError("Missing reader's desk")
        archive = archive.at_desk(key, site, actor.char_id, commissioned=commissioned)
    witness = actor.char_id if commissioned and actor.alive and archive.desk_site else ""
    return analyse(archive, key, grammar, skills, world.year, cursor, witness=witness), skills, cursor


def study_note(
    archive: Archive, key: Key, reading: Reading, skills: dict[str, int], cursor: int,
    culture: str | None, guess: str | None,
) -> dict[str, Any]:
    if (reading.choices and guess not in reading.choices) or (not reading.choices and guess is not None):
        raise ValueError("Choose one remaining reading, only for a role question")
    method = "reject" if reading.choices and guess != reading.answer else reading.method
    known = list(reading.known)
    if method == "trace":
        known.append(reading.unknown[0])
    published = method not in {"trace", "reject"}
    words = reading.forms if published else {root: reading.forms[root] for root in known}
    proof: dict[str, Any] = {}
    if reading.testimony:
        proof["testimony"] = reading.testimony
    if reading.deliveries:
        proof["deliveries"] = reading.deliveries
    if reading.quote_loans:
        proof["quote_loans"] = True
    if reading.clues is not None:
        proof["clues"] = {k: c.to_dict() for k, c in reading.clues.items()}
    if reading.comparisons is not None:
        proof["comparisons"] = {k: c.to_dict() for k, c in reading.comparisons.items()}
    return {**proof, "action": "study", **provenance(archive.originals[key], culture),
            "skills": skills, "cursor": cursor, "guess": guess, "method": method,
            "words": words, "published": published, "pattern": reading.pattern if published else None,
            "citations": list(reading.citations)}


def sources(archive: Archive, key: Key, note: dict[str, Any]) -> list[str]:
    # First link directly to the find. Only a completed reading reveals the source in a causal graph.
    causes = [archive.finds[key].record_id]
    if archive.notes[key]:
        causes.append(archive.notes[key][-1].record_id)
    causes.extend(note["citations"])
    causes.extend(note.get("deliveries", {}).values())
    if note["published"]:
        causes.append(key.source_id)
    return list(dict.fromkeys(causes))


def summary_key(receipt: dict[str, Any]) -> str:
    if receipt["action"] == "dig":
        return "events.tablet_excavated.summary"
    if receipt["published"]:
        return "events.tablet_studied.summary"
    return "chronicle.note." + receipt["method"]


def _field_site(archive: Archive, event: WorldEventRecord, culture: str) -> Original | None:
    # Leave the deepest strata for intentional expeditions. A community opens at
    # most one unsolicited trench per site in a generation.
    if any(key.site_id == event.location_id and event.year - find.year < 40
           and find.render_params["chronicle"]["culture"] == culture for key, find in archive.finds.items()):
        return None
    candidates = (item for item in archive.buried(event.year, event.location_id)
                  if item.tablet.culture_key != culture)
    return max(candidates, key=lambda item: item.event.year, default=None)


def knowledge_discovery(event: WorldEventRecord) -> bool:
    return event.kind == "discovery" and event.render_params.get("extra_key") == "discovery_extra_knowledge"


def on_discovery(world: World, event: WorldEventRecord) -> WorldEventRecord:
    """A real local knowledge discovery can open a trench or advance one community study.

    Reuse the event and the actor it actually selected. No extra roll, actor,
    simulated day or record id. Deliberate player projects stay in player hands.
    """
    if (not knowledge_discovery(event) or not event.primary_actor_id or not event.location_id
            or event.year != world.year or event.visibility != "public"
            or world.year - world.language_origin_year < BURIAL_YEARS):
        return event
    actor = world.get_character_by_id(event.primary_actor_id)
    if (not actor or not actor.alive or not actor.culture_key or actor.active_adventure_id
            or world.character_presence_location_id(actor) != event.location_id):
        return event
    archive = Archive.current(world)
    culture = actor.culture_key
    for key in archive.unread():
        find = archive.finds[key]
        if (not knowledge_discovery(find) or find.render_params["chronicle"]["culture"] != culture
                or any(not knowledge_discovery(note) for note in archive.notes[key])):
            continue
        reading, skills, cursor = prepare(world, archive, key, actor, commissioned=False)
        note = study_note(archive, key, reading, skills, cursor, culture, reading.infer_role())
        params = dict(event.render_params, chronicle=note, layer=archive.originals[key].event.year)
        return replace(event, render_params=params,
                       cause_event_ids=list(dict.fromkeys([*event.cause_event_ids, *sources(archive, key, note)])))
    if original := _field_site(archive, event, culture):
        params = dig_params(original, actor.name, culture)
        return replace(event, render_params={**event.render_params, **params})
    return event
