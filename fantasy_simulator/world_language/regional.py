"""A dated local branch needs multiple migrant generations and geographic separation.

The settlement's founding tablet is still written in its former language. Its
receipt and the split immediately after it are the only durable state. Later
scribes, readers and children consult that same ordered ledger.
"""

from __future__ import annotations

from hashlib import sha256
import re
from typing import TYPE_CHECKING, Any, Sequence

from ..language.innovation_rules import MIGRATION_CONTACT
from ..language.state import LanguageEvolutionRecord
from .branches import register_daughter_language

if TYPE_CHECKING:
    from ..character import Character
    from ..content.setting_bundle_schema import WorldDefinition
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from ..world_event.models import WorldEventRecord

SEPARATION_YEARS = 50
DIALECT = "regional_split"
ALIGNMENT = "regional_contact"


def _key(site: str) -> str:
    if re.fullmatch("[a-z0-9_]{1,58}", site):
        return "local_" + site
    return "local_" + sha256(site.encode("utf-8")).hexdigest()[:32]


def vernacular(
    history: Sequence[LanguageEvolutionRecord], site: str, parent: str, *, cursor: int | None = None,
) -> str:
    """Community at a history prefix. Hand-authored splits do not relocate speakers."""
    key = _key(site)
    limit = len(history) if cursor is None else cursor
    if not 0 <= limit <= len(history):
        raise ValueError("Invalid local language date")
    for index in range(limit - 1, -1, -1):
        change = history[index]
        if change.cause_key == DIALECT and change.language_key == key and change.kind == "split":
            return key
    return parent


def language_at(
    definition: WorldDefinition, history: Sequence[LanguageEvolutionRecord], site: str, *, cursor: int | None = None,
) -> str:
    seed = definition.site_seed_by_id(site)
    if not seed or not seed.language_key:
        return ""
    return vernacular(history, site, seed.language_key, cursor=cursor)


def local_language(world: World, site: str) -> str:
    return language_at(world._setting_bundle.world_definition, world.language_evolution_history, site)


def _neighbors(definition: WorldDefinition, site: str, parent: str) -> set[str]:
    roads = set()
    for route in definition.route_seeds:
        endpoints = (route.from_site_id, route.to_site_id)
        if site not in endpoints:
            continue
        neighbor = definition.site_seed_by_id(endpoints[1] if endpoints[0] == site else endpoints[0])
        if neighbor and neighbor.language_key == parent:
            roads.add(route.route_id)
    return roads


def _barriers(
    definition: WorldDefinition, site: str, parent: str, year: int, events: Sequence[WorldEventRecord],
) -> list[str] | None:
    """Every direct road to another parent-language community must have stayed closed."""
    pending = _neighbors(definition, site, parent)
    blocked = []
    for event in reversed(events):
        if not pending:
            break
        if event.kind not in {"route_blocked", "route_reopened"}:
            continue
        route = event.render_params.get("route_id")
        if route not in pending:
            continue
        if event.kind != "route_blocked" or year - event.year < SEPARATION_YEARS:
            return None
        pending.remove(route)
        blocked.append(event.record_id)
    return blocked if not pending else None


def founding(
    world: World, site: str, speech: dict[str, Any], earlier: WorldEventRecord,
) -> dict[str, Any] | None:
    definition = world._setting_bundle.world_definition
    seed = definition.site_seed_by_id(site)
    if (not definition.regional_annals or not seed or speech["recipient"] != seed.language_key
            or earlier.location_id != site or world.year - earlier.year < SEPARATION_YEARS
            or any(d.language_key == _key(site) for d in world.language_engine.language_definitions)):
        return None
    barriers = _barriers(definition, site, seed.language_key, world.year, world.event_records)
    if barriers is None:
        return None
    home_roads = _neighbors(definition, site, seed.language_key)
    if any(not edge.blocked and edge.route_id in home_roads for edge in world.get_routes_for_site(site)):
        return None
    parent = next(d for d in definition.languages if d.language_key == seed.language_key)
    name = f"{parent.display_name} · {seed.name}"[:80].strip()
    return {"key": _key(site), "name": name, "barriers": barriers}


def _alignment(
    grammar: LanguageGrammar, split: LanguageEvolutionRecord, cursor: int, donor: str,
) -> LanguageEvolutionRecord | None:
    """Two generations of contact can shift one feature. Keep the rest of the inherited grammar."""
    native = grammar.syntax(split.language_key, cursor=cursor)
    other = grammar.syntax(donor, cursor=cursor)
    for parameter in ("clause_order", "adposition"):
        value = getattr(other, parameter)
        if value != getattr(native, parameter):
            return LanguageEvolutionRecord(
                split.year, split.language_key, kind="syntax", cause_key=ALIGNMENT, cause_event_id=split.cause_event_id,
                payload={"parameter": parameter, "value": value},
            )
    return None


def settle(world: World, event: WorldEventRecord, founder: Character) -> None:
    speech = event.render_params["arrival_speech"]
    dialect = speech.get("dialect")
    if not dialect or not event.tablets:
        return
    key, parent = dialect["key"], speech["recipient"]
    split = register_daughter_language(world, parent_key=parent, language_key=key, display_name=dialect["name"],
                                       cause_key=DIALECT, cause_event_id=event.record_id)
    history = world.language_evolution_history
    grammar = world.language_engine.grammar_at(history)
    if shift := _alignment(grammar, split, len(history), speech["donor"]):
        history.append(shift)
    for actor in world.characters:
        if not actor.alive or world.character_presence_location_id(actor) != event.location_id:
            continue
        ability = actor.known_languages.get(parent, 0)
        if actor is founder:
            ability = max(45, ability)
        if ability >= 35:
            actor.known_languages[key] = ability


def _check_parent(
    definition: WorldDefinition, change: LanguageEvolutionRecord, site: str, speech: dict[str, Any],
) -> str:
    seed = definition.site_seed_by_id(site)
    if (not definition.regional_annals or not seed or speech.get("recipient") != seed.language_key
            or change.language_key != _key(site) or change.payload.get("parent_key") != seed.language_key):
        raise ValueError("Invalid home of regional language")
    parent = next((d for d in definition.languages if d.language_key == seed.language_key), None)
    if not parent or change.payload.get("evolution_interval_years") != str(parent.evolution_interval_years):
        raise ValueError("Invalid inherited evolution interval")
    return parent.language_key


def _check_foundation(
    definition: WorldDefinition, change: LanguageEvolutionRecord, index: int, event: WorldEventRecord,
    prior: WorldEventRecord | None, events: Sequence[WorldEventRecord],
) -> None:
    from .arrivals import repeated_arrival

    speech = event.render_params["arrival_speech"]
    dialect = speech["dialect"]
    site = event.location_id or ""
    parent = _check_parent(definition, change, site, speech)
    if (not isinstance(dialect, dict) or not isinstance(speech.get("donor"), str)
            or event.kind != MIGRATION_CONTACT or not prior or not repeated_arrival(event, prior)
            or prior.location_id != site or event.year - prior.year < SEPARATION_YEARS
            or change.year != event.year or speech.get("cursor") != index or change.kind != "split"):
        raise ValueError("Invalid regional language split")
    barriers = _barriers(definition, site, parent, event.year, events)
    expected = dict(key=change.language_key, name=change.payload.get("display_name"), barriers=barriers)
    if barriers is None or dialect != expected or not {prior.record_id, *barriers} <= set(event.cause_event_ids):
        raise ValueError("Missing geographic or generational evidence of a dialect")


def validate_dialects(
    definition: WorldDefinition, grammar: LanguageGrammar | None, events: list[WorldEventRecord],
) -> None:
    history = grammar.history.history if grammar else ()
    pending = {i: c for i, c in enumerate(history) if c.cause_key in (DIALECT, ALIGNMENT)}
    arrivals: dict[str, WorldEventRecord] = {}
    for n, event in enumerate(events):
        if event.kind != MIGRATION_CONTACT:
            continue
        speech = event.render_params.get("arrival_speech")
        if not isinstance(speech, dict):
            continue
        arrivals[event.record_id] = event
        if "dialect" not in speech:
            continue
        index = speech.get("cursor")
        if type(index) is not int or not isinstance(speech.get("earlier"), str):
            raise ValueError("Invalid dialect date or earlier speaker")
        change = pending.pop(index, None)
        if not grammar or not change or change.cause_key != DIALECT or change.cause_event_id != event.record_id:
            raise ValueError("Missing dialect registration")
        prior = arrivals.get(speech["earlier"])
        _check_foundation(definition, change, index, event, prior, events[:n])
        expected = _alignment(grammar, change, index + 1, speech["donor"])
        if expected and pending.pop(index + 1, None) != expected:
            raise ValueError("Invalid grammar at regional split")
    if pending:
        raise ValueError("Regional language has no matching settlement")
