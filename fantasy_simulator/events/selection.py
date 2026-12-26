"""Random event selection helpers for EventSystem."""

from __future__ import annotations

import random
from itertools import combinations
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from ..character_model.culture import MarriageCustoms, prefer_sparring
from ..character_model.kinship import spouse_status
from ..character_model.life_stages import can_participate, life_stages
from .lifecycle import is_character_mature
from ..world_event.models import EventResult
from .combat import resolve_sparring_event
from .family import resolve_birth_event
from .relationships import resolve_relationship_turning_point_event
from ..world_actor.population import has_population_capacity

if TYPE_CHECKING:
    from ..character import Character
    from . import EventSystem
    from ..world import World


EVENT_WEIGHTS: Dict[str, int] = {
    "meeting": 30,
    "journey": 25,
    "skill_training": 20,
    "discovery": 10,
    "battle": 15,
    "marriage": 5,
    "relationship_turning_point": 7,
}
BIRTH_EVENT_WEIGHT = 3


def eligible_random_event_characters(
    characters: List["Character"], world: "World | None" = None, *, event: str | None = None,
) -> List["Character"]:
    """Return currently available actors; optionally require eligibility for an authored kind."""
    return [
        char
        for char in characters
        if char.alive and char.active_adventure_id is None and char.injury_status != "dying"
        and (world is None or _matches_stage(char, world, event))
    ]


def _matches_stage(char: Character, world: World, event: str | None) -> bool:
    if event is not None:
        return can_participate(char, world, event)
    return any(can_participate(char, world, kind) for kind in (*EVENT_WEIGHTS, "birth"))


def find_collocated_pair(alive: List["Character"], rng: Any = random) -> Optional[Tuple["Character", "Character"]]:
    """Pick two eligible characters from the same location, if any."""
    by_loc: Dict[str, List["Character"]] = {}
    for character in alive:
        group = by_loc.setdefault(character.location_id, [])
        group.append(character)
    valid = [chars for chars in by_loc.values() if len(chars) >= 2]
    if not valid:
        return None
    group = rng.choice(valid)
    char1, char2 = rng.sample(group, 2)
    return char1, char2


def find_romance_pair(
    alive: List["Character"], rng: Any = random, *, world: "World | None" = None,
) -> Optional[Tuple["Character", "Character"]]:
    """Pick a collocated unmarried pair, preferring existing affection."""
    customs = None
    if world is not None:
        alive = [c for c in alive if can_participate(c, world, "marriage")]
        if world._setting_bundle.world_definition.culture_rules:
            customs = MarriageCustoms(world)
    pairs: List[Tuple["Character", "Character"]] = []
    weights: List[float] = []
    by_loc: Dict[str, List["Character"]] = {}
    for character in alive:
        by_loc.setdefault(character.location_id, []).append(character)
    for group in by_loc.values():
        singles = (person for person in group if person.spouse_id is None)
        for char1, char2 in combinations(singles, 2):
            if customs and customs.restrictions(char1, char2):
                continue
            avg_rel = (char1.get_relationship(char2.char_id) + char2.get_relationship(char1.char_id)) / 2
            pairs.append((char1, char2))
            weights.append(max(1.0, 1.0 + avg_rel))
    if pairs:
        return rng.choices(pairs, weights=weights, k=1)[0]
    if customs:
        anniversaries = [(a, b) for group in by_loc.values() for a, b in combinations(group, 2)
                         if a.spouse_id == b.char_id and b.spouse_id == a.char_id]
        return rng.choice(anniversaries) if anniversaries else None
    return find_collocated_pair(alive, rng=rng)


def _can_be_parent(char: "Character", world: "World | None") -> bool:
    return is_character_mature(char, world) and (world is None or can_participate(char, world, "birth"))


def birth_pairs(
    alive: List["Character"], world: "World | None" = None,
) -> List[Tuple["Character", "Character"]]:
    """Return collocated married pairs eligible for a generational event."""
    pairs: List[Tuple["Character", "Character"]] = []
    seen: set[frozenset[str]] = set()
    by_id = {char.char_id: char for char in alive}
    for char in alive:
        if not char.spouse_id or not _can_be_parent(char, world):
            continue
        spouse = by_id.get(char.spouse_id)
        if spouse is None or spouse_status(char, spouse) != "current":
            continue
        if not _can_be_parent(spouse, world) or spouse.location_id != char.location_id:
            continue
        pair_key = frozenset((char.char_id, spouse.char_id))
        if pair_key in seen:
            continue
        seen.add(pair_key)
        pairs.append((char, spouse))
    return pairs


def _birth_rates(pairs: list[tuple[Character, Character]], world: World | None) -> list[float]:
    """One relative rate per couple, based symmetrically on their mean lifespan."""
    if world is None or world._setting_bundle.world_definition.lifecycle_reference_lifespan_years is None:
        return []
    return [2.0 / (1.0 / life_stages(a, world).rate + 1.0 / life_stages(b, world).rate) for a, b in pairs]


def _choose_parents(
    pairs: list[tuple[Character, Character]], rates: list[float], rng: Any,
) -> tuple[Character, Character]:
    if rates and len(set(rates)) > 1:
        return rng.choices(pairs, weights=rates, k=1)[0]
    return rng.choice(pairs)


def find_birth_pair(
    alive: List["Character"], rng: Any = random, *, world: "World | None" = None,
) -> Optional[Tuple["Character", "Character"]]:
    """Pick a collocated married pair for a generational event."""
    pairs = birth_pairs(alive, world)
    return _choose_parents(pairs, _birth_rates(pairs, world), rng) if pairs else None


def _pair_event(
    event_system: EventSystem, kind: str, candidates: list[Character], world: World, rng: Any,
) -> EventResult | None:
    pair = (find_romance_pair(candidates, rng=rng, world=world) if kind == "marriage"
            else find_collocated_pair(candidates, rng=rng))
    if pair is None:
        return None
    if kind == "battle" and prefer_sparring(world, *pair):
        return resolve_sparring_event(*pair, world, rng=rng)
    handlers = {
        "marriage": event_system.event_marriage,
        "battle": event_system.event_battle,
        "relationship_turning_point": resolve_relationship_turning_point_event,
        "meeting": event_system.event_meeting,
    }
    return handlers[kind](*pair, world, rng=rng)


def _candidate_pools(eligible: list[Character], world: World) -> dict[str, list[Character]]:
    if not world._setting_bundle.world_definition.lifecycle_minimum_stages:
        candidates = [c for c in eligible if can_participate(c, world, "meeting")]
        return dict.fromkeys(EVENT_WEIGHTS, candidates)
    return {kind: [c for c in eligible if can_participate(c, world, kind)] for kind in EVENT_WEIGHTS}


def generate_random_event(
    event_system: "EventSystem",
    characters: List["Character"],
    world: "World",
    rng: Any = random,
) -> Optional[EventResult]:
    """Choose one eligible ambient event, retaining the legacy draw order without authored rules."""
    eligible = eligible_random_event_characters(characters)
    if not eligible:
        return None

    pools = _candidate_pools(eligible, world)
    event_types = [kind for kind in EVENT_WEIGHTS if pools[kind]]
    weights: list[float] = [EVENT_WEIGHTS[kind] for kind in event_types]
    pairs = birth_pairs(eligible, world) if has_population_capacity(world) else []
    rates = _birth_rates(pairs, world)
    if pairs:
        event_types.append("birth")
        weights.append(BIRTH_EVENT_WEIGHT * (sum(rates) / len(rates) if rates else 1))
    if not event_types:
        return None
    chosen_type = rng.choices(event_types, weights=weights, k=1)[0]

    if chosen_type == "birth" and pairs:
        return resolve_birth_event(*_choose_parents(pairs, rates, rng), world, rng=rng)

    if chosen_type in ("marriage", "battle", "meeting", "relationship_turning_point", "birth"):
        if chosen_type != "birth":
            result = _pair_event(event_system, chosen_type, pools[chosen_type], world, rng)
            if result is not None:
                return result
        fallback = [kind for kind in ("skill_training", "discovery", "journey") if pools[kind]]
        if not fallback:
            return None
        chosen_type = rng.choice(fallback)

    char = rng.choice(pools[chosen_type])
    if chosen_type == "discovery":
        return event_system.event_discovery(char, world, rng=rng)
    if chosen_type == "journey":
        return event_system.event_journey(char, world, rng=rng)
    return event_system.event_skill_training(char, world, rng=rng)
