"""Runtime language state and evolution records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from .grammar_schema import require_key, strings
from .utterance import GlossedToken
from .schema import (
    VALID_SOUND_CHANGE_CONTEXTS,
    VALID_SOUND_CHANGE_POSITIONS,
    SoundChangeRuleDefinition,
    sound_change_rules_from_payload,
)


def _string_list_payload(payload: Any, *, field_name: str) -> List[str]:
    if payload is None:
        return []
    if not isinstance(payload, list) or any(not isinstance(item, str) for item in payload):
        raise ValueError(f"{field_name} must be a list of strings")
    return list(payload)


@dataclass
class LanguageEvolutionRecord:
    """A deterministic language innovation applied at a specific year."""

    year: int
    language_key: str
    source_token: str = ""
    target_token: str = ""
    added_name_stem: str = ""
    added_toponym_suffix: str = ""
    rule_key: str = ""
    rule_before: str = ""
    rule_after: str = ""
    rule_position: str = "any"
    rule_description: str = ""
    cause_key: str = ""
    cause_event_id: str = ""
    kind: str = "sound"
    payload: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.payload = strings(self.payload, "language change payload")
        self.validate()

    def validate(self) -> None:
        if type(self.year) is not int:
            raise ValueError("Language change year must be an integer")
        require_key(self.language_key, "language_key")
        if any(not isinstance(v, str) for k, v in vars(self).items() if k not in ("year", "payload")):
            raise ValueError("Language change fields must be strings")
        if self.kind not in ("sound", "syntax", "morphology", "lexical", "borrowing", "split"):
            raise ValueError(f"Unknown language change kind: {self.kind}")
        if self.rule_position not in VALID_SOUND_CHANGE_POSITIONS or not {
            self.rule_before, self.rule_after
        } <= VALID_SOUND_CHANGE_CONTEXTS:
            raise ValueError("Invalid sound change position or context")
        if self.kind == "sound":
            if self.payload or (self.target_token and not self.source_token):
                raise ValueError("Invalid sound change payload")
        elif not self.payload or self.rule_position != "any" or any((
            self.source_token, self.target_token, self.added_name_stem, self.added_toponym_suffix,
            self.rule_key, self.rule_before, self.rule_after, self.rule_description,
        )):
            raise ValueError(f"Invalid payload for {self.kind}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            **({"kind": self.kind, "payload": dict(self.payload)} if self.kind != "sound" else {}),
            "year": self.year,
            "language_key": self.language_key,
            "source_token": self.source_token,
            "target_token": self.target_token,
            "added_name_stem": self.added_name_stem,
            "added_toponym_suffix": self.added_toponym_suffix,
            "rule_key": self.rule_key,
            "rule_before": self.rule_before,
            "rule_after": self.rule_after,
            "rule_position": self.rule_position,
            "rule_description": self.rule_description,
            "cause_key": self.cause_key,
            "cause_event_id": self.cause_event_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LanguageEvolutionRecord":
        try:
            return cls(**data)
        except TypeError as exc:
            raise ValueError("Invalid language change fields") from exc

    def to_rule_definition(self) -> SoundChangeRuleDefinition | None:
        if not self.source_token:
            return None
        key = self.rule_key or f"runtime:{self.language_key}:{self.year}:{self.source_token}>{self.target_token}"
        return SoundChangeRuleDefinition(
            rule_key=key,
            source=self.source_token,
            target=self.target_token,
            before=self.rule_before,
            after=self.rule_after,
            position=self.rule_position,
            description=self.rule_description,
        )


@dataclass
class LanguageRuntimeState:
    """Mutable simulation state layered on top of static language specs."""

    language_key: str
    applied_rules: List[SoundChangeRuleDefinition] = field(default_factory=list)
    derived_name_stems: List[str] = field(default_factory=list)
    derived_toponym_suffixes: List[str] = field(default_factory=list)

    def apply_record(self, record: LanguageEvolutionRecord) -> bool:
        """Replay local sound and naming material once, idempotently by key."""
        changed = False
        rule = record.to_rule_definition()
        if rule is not None and not any(existing.rule_key == rule.rule_key for existing in self.applied_rules):
            self.applied_rules.append(rule)
            changed = True
        if record.added_name_stem and record.added_name_stem not in self.derived_name_stems:
            self.derived_name_stems.append(record.added_name_stem)
            changed = True
        if record.added_toponym_suffix and record.added_toponym_suffix not in self.derived_toponym_suffixes:
            self.derived_toponym_suffixes.append(record.added_toponym_suffix)
            changed = True
        return changed

    def to_dict(self) -> Dict[str, Any]:
        return {
            "language_key": self.language_key,
            "applied_rules": [rule.to_dict() for rule in self.applied_rules],
            "derived_name_stems": list(self.derived_name_stems),
            "derived_toponym_suffixes": list(self.derived_toponym_suffixes),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LanguageRuntimeState":
        return cls(
            language_key=str(data.get("language_key", "")),
            applied_rules=sound_change_rules_from_payload(
                data.get("applied_rules", []),
                field_name="language_runtime_state.applied_rules",
            ),
            derived_name_stems=_string_list_payload(
                data.get("derived_name_stems", []),
                field_name="language_runtime_state.derived_name_stems",
            ),
            derived_toponym_suffixes=_string_list_payload(
                data.get("derived_toponym_suffixes", []),
                field_name="language_runtime_state.derived_toponym_suffixes",
            ),
        )


@dataclass(frozen=True)
class LocationNameHistoryRecord:
    """Durable history entry for a location name observed in a language."""

    location_id: str
    year: int
    surface: str
    name_kind: str
    language_key: str = ""
    previous_surface: str = ""
    reason_key: str = ""
    source_event_id: str = ""
    origin: GlossedToken | None = None
    origin_stage: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            **({"origin": self.origin.to_dict(), "origin_stage": self.origin_stage} if self.origin else {}),
            "location_id": self.location_id,
            "year": int(self.year),
            "surface": self.surface,
            "name_kind": self.name_kind,
            "language_key": self.language_key,
            "previous_surface": self.previous_surface,
            "reason_key": self.reason_key,
            "source_event_id": self.source_event_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LocationNameHistoryRecord":
        return cls(
            origin=GlossedToken.from_dict(data["origin"]) if "origin" in data else None,
            origin_stage=str(data.get("origin_stage", "")),
            location_id=str(data.get("location_id", "")),
            year=int(data.get("year", 0)),
            surface=str(data.get("surface", "")),
            name_kind=str(data.get("name_kind", "")),
            language_key=str(data.get("language_key", "")),
            previous_surface=str(data.get("previous_surface", "")),
            reason_key=str(data.get("reason_key", "")),
            source_event_id=str(data.get("source_event_id", "")),
        )
