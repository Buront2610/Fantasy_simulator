"""Bundle choices for changes prompted by canonical world events."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .grammar_schema import STANDARD_MARKERS, SYNTAX_VALUES, mapping, require_key, strings

if TYPE_CHECKING:
    from ..content.setting_bundle import WorldDefinition


ROAD_CONTACT = frozenset({"route_reopened", "road_repaired"})
MEDICINE_CONTACT = "adventure_medicine_given"
MIGRATION_CONTACT = "migrant_speech"
SPOKEN_LOANS = {MEDICINE_CONTACT: "remedy", MIGRATION_CONTACT: "traveller"}
CONTACT = ROAD_CONTACT | frozenset(SPOKEN_LOANS)
TRIGGERS = CONTACT | {
    "route_blocked", "location_renamed", "location_faction_changed", "era_shifted", "civilization_phase_drifted",
    "war_declared", "war_ended", "war_battle",
}
FIELDS = {
    "borrowing": {"root_key"},
    "syntax": {"parameter"},
    "morphology": {"morpheme_key"},
    "lexical": {"root_key", "modifier", "head"},
}


@dataclass(frozen=True)
class LanguageInnovation:
    trigger: str
    kind: str
    min_interval_years: int
    payload: dict[str, str]
    language_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trigger": self.trigger, "kind": self.kind, "min_interval_years": self.min_interval_years,
            "payload": dict(self.payload), **({"language_key": self.language_key} if self.language_key else {}),
        }

    @classmethod
    def from_dict(cls, raw: object) -> LanguageInnovation:
        data = mapping(raw, "language_innovations")
        if data.keys() - {"trigger", "kind", "min_interval_years", "payload", "language_key"}:
            raise ValueError("Unknown language_innovations field")
        interval = data.get("min_interval_years")
        if type(interval) is not int:
            raise ValueError("Invalid language innovation interval")
        return cls(
            require_key(data.get("trigger"), "trigger"), require_key(data.get("kind"), "kind"), interval,
            strings(data.get("payload"), "language innovation payload"),
            require_key(data["language_key"], "language_key") if "language_key" in data else "",
        )

    def validate(self, languages: set[str], roots: set[str]) -> None:
        kind = require_key(self.kind, "innovation kind")
        trigger = require_key(self.trigger, "innovation trigger")
        if not isinstance(self.language_key, str) or (self.language_key and self.language_key not in languages):
            raise ValueError("Invalid language innovation language_key")
        if trigger not in TRIGGERS or (kind in ("syntax", "borrowing") and trigger not in CONTACT):
            raise ValueError(f"Invalid language innovation trigger for {kind}")
        if type(self.min_interval_years) is not int or self.min_interval_years < 1:
            raise ValueError("Invalid language innovation interval")
        data = strings(self.payload, "language innovation payload")
        if kind not in FIELDS or data.keys() != FIELDS[kind]:
            raise ValueError(f"Invalid language innovation fields for {kind}")
        if trigger in SPOKEN_LOANS and (kind != "borrowing" or data["root_key"] != SPOKEN_LOANS[trigger]):
            raise ValueError(f"This contact can only transmit the {SPOKEN_LOANS[trigger]} word")
        if kind == "syntax" and data["parameter"] not in {*SYNTAX_VALUES, "drops_subject"}:
            raise ValueError("Invalid language innovation syntax parameter")
        if kind == "morphology" and data["morpheme_key"] not in STANDARD_MARKERS:
            raise ValueError("Invalid language innovation morpheme")
        if kind in ("lexical", "borrowing") and not set(data.values()) <= roots:
            raise ValueError("Unknown language innovation root")


def validate_innovations(definition: WorldDefinition) -> None:
    rules = definition.language_innovations
    if not isinstance(rules, list) or any(not isinstance(r, LanguageInnovation) for r in rules):
        raise ValueError("language_innovations must be a list of LanguageInnovation rules")
    if not rules:
        return
    languages = {item.language_key for item in definition.languages}
    roots = {item.root_key for item in definition.semantic_roots}
    seen: set[tuple[str, str, str]] = set()
    compounds: set[str] = set()
    parts: set[str] = set()
    for rule in rules:
        rule.validate(languages, roots)
        key = (rule.trigger, rule.kind, rule.language_key)
        if key in seen:
            raise ValueError("Duplicate language innovation rule")
        seen.add(key)
        if rule.kind == "lexical":
            compounds.add(rule.payload["root_key"])
            parts.update((rule.payload["modifier"], rule.payload["head"]))
    # Prevent a coined name from doubling itself on every recurrence.
    if compounds & parts:
        raise ValueError("Language innovation compound roots cannot feed other compounds")
