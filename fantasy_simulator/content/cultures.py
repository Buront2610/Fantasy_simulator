"""Optional customs keyed by the existing, stable culture inspection IDs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .setting_bundle_schema_world import WorldDefinition


RELATIONS = frozenset({"lineal", "siblings", "avuncular", "first_cousins"})


def _identifiers(value: Any, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(key, str) and key.strip() for key in value):
        raise ValueError(f"culture_rules.{field} must be a list of identifiers")
    return tuple(value)


@dataclass(frozen=True)
class CultureRule:
    culture_key: str
    home_site_ids: tuple[str, ...] = ()
    allow_cross_race: bool = True
    excluded_relations: tuple[str, ...] = ()
    friendly_sparring: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "culture_key": self.culture_key,
            "home_site_ids": list(self.home_site_ids),
            "allow_cross_race": self.allow_cross_race,
            "excluded_relations": list(self.excluded_relations),
            **({"friendly_sparring": True} if self.friendly_sparring else {}),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CultureRule:
        if not isinstance(data, dict) or set(data) - {
            "culture_key", "home_site_ids", "allow_cross_race", "excluded_relations", "friendly_sparring",
        }:
            raise ValueError("Invalid culture_rules entry")
        return cls(
            culture_key=data.get("culture_key", ""),
            home_site_ids=_identifiers(data.get("home_site_ids", []), "home_site_ids"),
            allow_cross_race=data.get("allow_cross_race", True),
            friendly_sparring=data.get("friendly_sparring", False),
            excluded_relations=_identifiers(data.get("excluded_relations", []), "excluded_relations"),
        )


def decode_culture_rules(data: Any) -> list[CultureRule]:
    if not isinstance(data, list):
        raise ValueError("culture_rules must be a list")
    return [CultureRule.from_dict(rule) for rule in data]


def _validate_subset(keys: tuple[str, ...], allowed: set[str] | frozenset[str], field: str) -> None:
    if not isinstance(keys, tuple) or any(not isinstance(k, str) or k not in allowed for k in keys):
        raise ValueError(f"Invalid culture_rules.{field}")
    if len(set(keys)) != len(keys):
        raise ValueError(f"Duplicate culture_rules.{field}")


def validate_culture_rules(definition: WorldDefinition, site_ids: set[str]) -> None:
    rules = definition.culture_rules
    if not isinstance(rules, list) or not all(isinstance(rule, CultureRule) for rule in rules):
        raise ValueError("culture_rules must contain CultureRule entries")
    available = {entry.key for entry in definition.culture_entries()}
    unassigned = set(site_ids)
    for rule in rules:
        if not isinstance(rule.culture_key, str) or rule.culture_key not in available:
            raise ValueError(f"Unknown or duplicate culture_rules.culture_key: {rule.culture_key!r}")
        available.remove(rule.culture_key)
        if type(rule.allow_cross_race) is not bool:
            raise ValueError("culture_rules.allow_cross_race must be a boolean")
        if type(rule.friendly_sparring) is not bool:
            raise ValueError("culture_rules.friendly_sparring must be a boolean")
        _validate_subset(rule.excluded_relations, RELATIONS, "excluded_relations")
        _validate_subset(rule.home_site_ids, unassigned, "home_site_ids")
        unassigned.difference_update(rule.home_site_ids)
