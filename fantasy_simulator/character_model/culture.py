"""Membership at registration and customs shared by a pair of characters."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Iterable

from .kinship import KinshipIndex, build_kinship_index

if TYPE_CHECKING:
    from ..character import Character
    from ..content.setting_bundle import WorldDefinition
    from ..world import World


def validate_memberships(definition: WorldDefinition, characters: Iterable[Character]) -> None:
    known = None
    for actor in characters:
        key = actor.culture_key
        if key is None:
            continue
        if known is None:
            known = {entry.key for entry in definition.culture_entries()}
        if not isinstance(key, str) or key not in known:
            raise ValueError(f"Unknown culture_key for {actor.char_id}: {key!r}")


def local_culture(definition: WorldDefinition, site_id: str) -> str | None:
    return next((rule.culture_key for rule in definition.culture_rules if site_id in rule.home_site_ids), None)


def child_culture(world: World, first: Character, second: Character, rng: Any) -> str | None:
    """One household custom wins, then the birthplace, then a seeded tie break."""
    parents = sorted({key for key in (first.culture_key, second.culture_key) if key is not None})
    if len(parents) < 2:
        return parents[0] if parents else None  # registration supplies a local default
    local = local_culture(world._setting_bundle.world_definition, first.location_id or second.location_id)
    return local or rng.choice(parents)


def prefer_sparring(world: World, first: Character, second: Character) -> bool:
    """A chance encounter must be friendly by both participants' customs and history."""
    allowed = {rule.culture_key for rule in world._setting_bundle.world_definition.culture_rules
               if rule.friendly_sparring}
    if first.culture_key not in allowed or second.culture_key not in allowed:
        return False
    a, b = first.char_id, second.char_id
    trust = min(first.get_relationship(b), second.get_relationship(a))
    if trust < 0 or first.has_relation_tag(b, "rival") or second.has_relation_tag(a, "rival"):
        return False
    if trust >= 50 or (first.spouse_id == b and second.spouse_id == a):
        return True
    family = build_kinship_index(world)
    left, right = family.parents.get(a, ()), family.parents.get(b, ())
    return b in left or a in right or any(parent in family.members and parent in right for parent in left)


def _relation(index: KinshipIndex, first: str, second: str) -> str | None:
    if first not in index.members or second not in index.members:
        raise ValueError("Marriage customs require registered partners")
    comparison = index.compare(first, second)
    if comparison.lineal_relation:
        return "lineal"
    if not comparison.shared_ancestors:
        return None
    closest = comparison.shared_ancestors[0]
    near, far = sorted((closest.first_generations, closest.second_generations))
    return {(1, 1): "siblings", (1, 2): "avuncular", (2, 2): "first_cousins"}.get((near, far))


class MarriageCustoms:
    """Share one lazily built ancestry projection across a single candidate draw."""

    def __init__(self, world: World, index: KinshipIndex | None = None) -> None:
        self._world = world
        self._index = index
        self.rules = {rule.culture_key: rule for rule in world._setting_bundle.world_definition.culture_rules}

    def restrictions(self, first: Character, second: Character) -> list[tuple[str, str]]:
        if first.char_id == second.char_id:
            raise ValueError("Marriage requires two different character IDs")
        if first.spouse_id == second.char_id and second.spouse_id == first.char_id:
            return []  # a policy change cannot invalidate an existing marriage
        keys = {key for key in (first.culture_key, second.culture_key) if key is not None}
        rules = [self.rules[key] for key in sorted(keys) if key in self.rules]
        reasons = [(rule.culture_key, "cross_race") for rule in rules
                   if first.race != second.race and not rule.allow_cross_race]
        if any(rule.excluded_relations for rule in rules):
            if self._index is None:
                self._index = build_kinship_index(self._world)
            relation = _relation(self._index, first.char_id, second.char_id)
            if relation:
                reasons.extend((rule.culture_key, relation) for rule in rules if relation in rule.excluded_relations)
        return reasons
