"""Immutable, optional authoring values. No simulation imports or generation on load."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Mapping

from .schema import SoundChangeRuleDefinition, sound_change_rules_from_payload

PARTS = frozenset(("noun", "verb", "adj", "adv", "particle"))
ORDERS = ("SOV", "SVO", "VSO", "VOS", "OVS", "OSV")
POSITIONS = ("prefix", "suffix", "particle_before", "particle_after")
CATEGORIES = ("number", "case", "tense", "person", "derivation", "polarity")
STANDARD_MARKERS = {
    "PL": ("number", "noun"), "ACC": ("case", "noun"), "GEN": ("case", "noun"),
    "PST": ("tense", "verb"), "FUT": ("tense", "verb"),
    "AGENT": ("derivation", "verb"), "PLACE": ("derivation", "noun"),
}
SYNTAX_VALUES = {
    "clause_order": ORDERS,
    "adjective_order": ("adj_noun", "noun_adj"),
    "genitive_order": ("gen_noun", "noun_gen"),
    "adposition": ("pre", "post"),
    "negation": ("particle_before_verb", "particle_after_verb"),
    "copula": ("zero", "verb"),
}
ROLE_TYPES = {
    "agent": ("noun",), "theme": ("noun",), "patient": ("noun",),
    "agent_title": ("noun",), "agent_quote": (),
    "agent_adj": ("adj",), "theme_adj": ("adj",), "patient_adj": ("adj",),
    "agent_gen": ("noun",), "theme_gen": ("noun",), "patient_gen": ("noun",),
    "instrument": ("noun",), "instrument_adposition": ("particle",),
    "place": ("noun", "adv"), "place_gen": ("noun",), "adposition": ("particle",), "adverb": ("adv",),
}


def require_key(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid {label}")
    return value


def mapping(data: object, label: str) -> dict[str, object]:
    if not isinstance(data, dict) or not all(isinstance(key, str) for key in data):
        raise ValueError(f"{label} must be an object")
    return dict(data)


def strings(data: object, label: str) -> dict[str, str]:
    fields = mapping(data, label)
    if not all(isinstance(value, str) for value in fields.values()):
        raise ValueError(f"{label} must contain only strings")
    return {key: str(value) for key, value in fields.items()}


def collection(data: object, label: str) -> list[object]:
    if not isinstance(data, list):
        raise ValueError(f"{label} must be a list")
    return list(data)


@dataclass(frozen=True)
class MorphemeDefinition:
    morpheme_key: str
    category: str
    form: str
    position: str = "suffix"
    applies_to: str = "noun"

    def __post_init__(self) -> None:
        require_key(self.morpheme_key, "morpheme_key")
        if self.category not in CATEGORIES or self.position not in POSITIONS or self.applies_to not in PARTS:
            raise ValueError(f"Invalid morpheme {self.morpheme_key}")
        expected = STANDARD_MARKERS.get(self.morpheme_key)
        if expected and (self.category, self.applies_to) != expected:
            raise ValueError(f"Incompatible category or part of speech for {self.morpheme_key}")
        if not isinstance(self.form, str) or any(ch.isspace() or ch == "+" for ch in self.form):
            raise ValueError(f"Invalid form for {self.morpheme_key}")

    @classmethod
    def from_dict(cls, data: object) -> MorphemeDefinition:
        try:
            return cls(**strings(data, "morpheme"))
        except TypeError as exc:
            raise ValueError("Invalid morpheme fields") from exc


@dataclass(frozen=True)
class MorphologyProfile:
    morphology_type: str
    morphemes: tuple[MorphemeDefinition, ...] = ()
    compound_head: str = "final"
    boundary_rules: tuple[SoundChangeRuleDefinition, ...] = ()

    def __post_init__(self) -> None:
        if self.morphology_type not in ("agglutinative", "isolating") or self.compound_head not in ("final", "initial"):
            raise ValueError("Invalid morphology type or compound head")
        keys = [item.morpheme_key for item in self.morphemes]
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate morpheme key")
        for rule in self.boundary_rules:
            # '+' identifies the seam. Interior occurrences are never rewritten.
            if rule.source.count("+") != 1 or not all(rule.source.split("+")) or rule.target.count("+") > 1:
                raise ValueError("Boundary rule must straddle a single '+' seam")
            if rule.position != "any" or rule.before or rule.after:
                raise ValueError("Boundary rules use an explicit seam, not sound-rule contexts")

    def to_dict(self) -> dict[str, object]:
        return {"morphology_type": self.morphology_type, "compound_head": self.compound_head,
                "morphemes": [asdict(item) for item in self.morphemes],
                "boundary_rules": [item.to_dict() for item in self.boundary_rules]}

    @classmethod
    def from_dict(cls, data: object) -> MorphologyProfile:
        fields = mapping(data, "morphology")
        if set(fields) - {"morphology_type", "compound_head", "morphemes", "boundary_rules"}:
            raise ValueError("Unknown morphology property")
        return cls(
            morphology_type=require_key(fields.get("morphology_type"), "morphology_type"),
            morphemes=tuple(MorphemeDefinition.from_dict(item)
                            for item in collection(fields.get("morphemes", []), "morphemes")),
            compound_head=require_key(fields.get("compound_head", "final"), "compound_head"),
            boundary_rules=tuple(sound_change_rules_from_payload(
                fields.get("boundary_rules", []), field_name="boundary_rules"
            )),
        )


@dataclass(frozen=True)
class SyntaxProfile:
    clause_order: str = "SOV"
    adjective_order: str = "adj_noun"
    genitive_order: str = "gen_noun"
    adposition: str = "post"
    negation: str = "particle_before_verb"
    copula: str = "zero"
    drops_subject: bool = False

    def __post_init__(self) -> None:
        for key, allowed in SYNTAX_VALUES.items():
            if getattr(self, key) not in allowed:
                raise ValueError(f"Invalid syntax parameter: {key}")
        if not isinstance(self.drops_subject, bool):
            raise ValueError("drops_subject must be boolean")

    @classmethod
    def from_dict(cls, data: object) -> SyntaxProfile:
        fields = mapping(data, "syntax")
        drops = fields.pop("drops_subject", False)
        if not isinstance(drops, bool) or set(fields) - SYNTAX_VALUES.keys():
            raise ValueError("Invalid syntax fields")
        base = cls()
        return cls(**{k: require_key(fields.get(k, getattr(base, k)), k) for k in SYNTAX_VALUES},
                   drops_subject=drops)


@dataclass(frozen=True)
class UtteranceFrame:
    frame_key: str
    predicate: str
    roles: Mapping[str, str]
    tense: str = "past"
    polarity: str = "positive"
    translation_key: str = ""
    plural: tuple[str, ...] = ()
    implicit_subject: bool = False

    def __post_init__(self) -> None:
        require_key(self.frame_key, "frame_key")
        require_key(self.predicate, "predicate")
        if self.tense not in ("past", "present", "future") or self.polarity not in ("positive", "negative"):
            raise ValueError("Invalid tense/polarity")
        if not isinstance(self.implicit_subject, bool) or set(self.roles) - ROLE_TYPES.keys():
            raise ValueError("Invalid frame roles")
        if ("theme" in self.roles) == ("agent" in self.roles):
            raise ValueError("Frame needs either agent or theme")
        if "instrument" in self.roles and "instrument_adposition" not in self.roles:
            raise ValueError("An instrument requires an adposition")
        for key in self.roles:
            require_key(self.roles[key], "role value")
            head = key.split("_")[0]
            if head not in self.roles or (key == "adposition" and "place" not in self.roles):
                raise ValueError(f"Missing head for {key}")
        if "agent_quote" in self.roles:
            quote = self.roles["agent_quote"]
            if "agent_title" not in self.roles or not quote.startswith("$") or len(quote) == 1:
                raise ValueError("An apposed quotation requires a title and a literal binding")
        if any(k not in self.roles or k not in ("agent", "theme", "patient") for k in self.plural):
            raise ValueError("Invalid plural role")

    def to_dict(self) -> dict[str, object]:
        return {**asdict(self), "plural": list(self.plural)}

    @classmethod
    def from_dict(cls, data: object) -> UtteranceFrame:
        fields = mapping(data, "utterance_frame")
        roles = strings(fields.pop("roles", {}), "roles")
        plural = tuple(require_key(x, "plural role") for x in collection(fields.pop("plural", []), "plural"))
        implicit = fields.pop("implicit_subject", False)
        if not isinstance(implicit, bool):
            raise ValueError("implicit_subject must be boolean")
        try:
            return cls(roles=roles, plural=plural, implicit_subject=implicit, **strings(fields, "frame"))
        except TypeError as exc:
            raise ValueError("Invalid utterance frame fields") from exc
