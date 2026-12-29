"""Attest a traveller's own speech and the community that received them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..character_model.culture import local_culture
from ..language.innovation_rules import MIGRATION_CONTACT
from ..language.lexeme import DeletedRoot

if TYPE_CHECKING:
    from ..character import Character
    from ..content.setting_bundle_schema import WorldDefinition
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from ..world_event.models import WorldEventRecord


# Two independent waves within living or recorded memory of the same host community.
CONTACT_YEARS = 150


def records_arrivals(world: World) -> bool:
    definition = world._setting_bundle.world_definition
    return bool(definition.culture_rules) and any(
        rule.trigger == MIGRATION_CONTACT for rule in definition.language_innovations
    )


def arriving_languages(world: World, actor: Character) -> None:
    """Arrivals already have a first language when they reach their new home."""
    if actor.known_languages or not records_arrivals(world):
        return
    definition = world._setting_bundle.world_definition
    native = world.language_engine.resolve_language(race=actor.race)
    if native is None:
        return
    actor.known_languages = {native.language_key: 90}
    site = definition.site_seed_by_id(actor.location_id)
    if site and site.language_key:
        actor.known_languages.setdefault(site.language_key, 45)
    for group in definition.language_communities:
        if group.is_lingua_franca:
            actor.known_languages.setdefault(group.language_key, 45)


def _predecessor(
    event: WorldEventRecord, year: int, speaker: str, speech: dict[str, Any],
) -> bool:
    if (event.kind != MIGRATION_CONTACT or not event.tablets or event.primary_actor_id == speaker
            or not 0 < year - event.year <= CONTACT_YEARS):
        return False
    old = event.render_params.get("arrival_speech")
    return (isinstance(old, dict) and speech.get("donor") != speech.get("recipient")
            and all(k in speech and old.get(k) == speech[k] for k in ("community", "donor", "recipient", "entry")))


def arrival_speech(world: World, actor: Character) -> dict[str, Any]:
    definition = world._setting_bundle.world_definition
    site = definition.site_seed_by_id(actor.location_id)
    community = local_culture(definition, actor.location_id)
    speakers = [(score, key) for key, score in actor.known_languages.items() if score >= 75]
    if not speakers or not community or not site or not site.language_key:
        return {}
    fluency, donor = max(speakers)
    grammar = world.language_engine.grammar_at(world.language_evolution_history)
    try:
        word = grammar.lexeme(donor, "traveller")
    except DeletedRoot:
        return {}
    speech = dict(community=community, donor=donor, recipient=site.language_key, fluency=fluency,
                  cursor=len(world.language_evolution_history), entry=word.introduced, form=word.surface)
    previous = next((e for e in reversed(world.event_records)
                     if _predecessor(e, world.year, actor.char_id, speech)), None)
    return {"arrival_speech": {**speech, "earlier": previous.record_id if previous else ""}}


def validate_arrival(definition: WorldDefinition, grammar: LanguageGrammar, event: WorldEventRecord) -> None:
    data = event.render_params.get("arrival_speech")
    site = definition.site_seed_by_id(event.location_id or "")
    if (not site or not site.language_key or not isinstance(data, dict) or not event.primary_actor_id
            or event.secondary_actor_ids or data.get("community") != local_culture(definition, site.location_id)
            or data.get("recipient") != site.language_key or not isinstance(data.get("donor"), str)
            or data["donor"] not in grammar.lexicon.languages
            or type(data.get("fluency")) is not int or not 75 <= data["fluency"] <= 100
            or not isinstance(data.get("earlier"), str) or type(data.get("cursor")) is not int):
        raise ValueError("Invalid migrant language or destination")
    _validate_form(grammar, event.year, data)


def _validate_form(grammar: LanguageGrammar, year: int, data: dict[str, Any]) -> None:
    cursor, records = data["cursor"], grammar.history.history
    if (not 0 <= cursor <= len(records) or (cursor and records[cursor - 1].year > year)
            or (cursor < len(records) and records[cursor].year < year)):
        raise ValueError("Invalid arrival date for the language record")
    word = grammar.lexeme(data["donor"], "traveller", year=year, cursor=cursor)
    if type(data.get("entry")) is not int or word.introduced != data["entry"] or word.surface != data.get("form"):
        raise ValueError("Invalid dated migrant word")


def earlier_arrival(event: WorldEventRecord) -> str:
    speech = event.render_params.get("arrival_speech", {})
    if not isinstance(speech, dict) or not isinstance(speech.get("earlier", ""), str):
        raise ValueError("Invalid arrival reference")
    return speech.get("earlier", "")


def repeated_arrival(
    event: WorldEventRecord, prior: WorldEventRecord | None,
) -> tuple[str, str] | None:
    speech = event.render_params.get("arrival_speech")
    if (not isinstance(speech, dict) or not prior or not event.tablets or not event.primary_actor_id
            or prior.record_id != speech.get("earlier") or prior.record_id == event.record_id
            or not _predecessor(prior, event.year, event.primary_actor_id, speech)):
        return None
    return speech["donor"], speech["recipient"]
