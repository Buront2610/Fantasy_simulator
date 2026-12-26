"""Frozen ancestry and dated innovations for the semantic grammar.

A bare parent reference points at its authored stage, not its living form.
An explicit split record points immediately *before* that record, even when
other parental innovations carry the same year. History order breaks ties.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from typing import Mapping, Protocol, Sequence

from .definitions import LanguageDefinition
from .phonology import RuleTrace
from .schema import SoundChangeRuleDefinition
from .state import LanguageEvolutionRecord

GENERATOR_VERSION = 1


class SoundEngine(Protocol):
    def evolve_stage(self, language_key: str, text: str, rules: Sequence[SoundChangeRuleDefinition]) -> str: ...

    def trace_stage(self, language_key: str, text: str,
                    rules: Sequence[SoundChangeRuleDefinition]) -> tuple[str, list[RuleTrace]]: ...

    def evolve_segments(self, language_key: str, segments: Sequence[str],
                        rules: Sequence[SoundChangeRuleDefinition]) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class Step:
    language: LanguageDefinition
    rules: tuple[SoundChangeRuleDefinition, ...]
    change: LanguageEvolutionRecord | None = None
    cursor: int = 0
    authored_only: bool = False

    @property
    def key(self) -> str:
        return self.language.language_key


@dataclass(frozen=True)
class Stage:
    steps: tuple[Step, ...]
    stage_id: str

    @property
    def key(self) -> str:
        return self.steps[-1].key

    def matches(self, identity: str) -> bool:
        """Early g1 references also included the author-facing display labels."""
        return self.stage_id == identity or _identity(self.steps, include_labels=True) == identity


def _static(language: LanguageDefinition, cursor: int) -> Step:
    shifts = tuple(SoundChangeRuleDefinition(
        rule_key=f"legacy:{language.language_key}:{old}>{new}", source=old, target=new,
    ) for old, new in language.sound_shifts.items() if old)
    return Step(language, shifts + tuple(language.sound_change_rules), cursor=cursor)


def _identity(steps: tuple[Step, ...], *, include_labels: bool = False) -> str:
    # JSON key sorting does not erase the order of the legacy shift map.
    trace = []
    for step in steps:
        data = step.change.to_dict() if step.change else step.language.to_dict()
        if not include_labels and not step.change:
            data.pop("display_name", None)
        trace.append((step.key, data, [rule.to_dict() for rule in step.rules]))
    digest = sha256(json.dumps(trace, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return f"g{GENERATOR_VERSION}:{max(step.cursor for step in steps)}:{digest}"


def split_cursors(
    languages: Mapping[str, LanguageDefinition], history: Sequence[LanguageEvolutionRecord],
) -> dict[str, int]:
    """Validate each explicit parting and index the last prefix both branches share."""
    if not any(event.kind == "split" for event in history):
        return {}
    splits: dict[str, int] = {}
    seen: set[str] = set()
    for index, event in enumerate(history):
        if event.kind == "split":
            key = event.language_key
            if key in splits or key not in languages or languages[key].parent_key not in languages:
                raise ValueError(f"Invalid or duplicate split: {key}")
            expected = {"parent_key": languages[key].parent_key}
            if "display_name" in event.payload:
                expected.update(display_name=languages[key].display_name,
                                evolution_interval_years=str(languages[key].evolution_interval_years))
            if event.payload != expected:
                raise ValueError(f"Split does not match ancestry: {key}")
            if key in seen:
                raise ValueError(f"Change predates split: {key}")
            splits[key] = index
        seen.add(event.language_key)
    for key, cursor in splits.items():
        if splits.get(languages[key].parent_key, -1) >= cursor:
            raise ValueError(f"Parent language does not yet exist at split: {key}")
    return splits


def inherited_sound_rules(
    languages: Mapping[str, LanguageDefinition], history: Sequence[LanguageEvolutionRecord],
) -> dict[str, tuple[SoundChangeRuleDefinition, ...]]:
    """Freeze a parent's local changes when an authored or newly registered child splits."""
    splits = split_cursors(languages, history)
    if not splits:
        return {}
    pending: dict[str, list[SoundChangeRuleDefinition]] = {languages[key].parent_key: [] for key in splits}
    result: dict[str, tuple[SoundChangeRuleDefinition, ...]] = {}
    for event in history:
        key = event.language_key
        if event.kind == "split":
            result[key] = tuple(pending[languages[key].parent_key])
        elif key in pending and (rule := event.to_rule_definition()):
            pending[key].append(rule)
    return result


class Chronology:
    """Build local steps only. A later parent recording cannot enter a closed branch."""

    def __init__(self, languages: Mapping[str, LanguageDefinition],
                 history: Sequence[LanguageEvolutionRecord]) -> None:
        self.languages = languages
        self.history = tuple(LanguageEvolutionRecord.from_dict(r.to_dict()) for r in history)
        self.splits = split_cursors(languages, self.history)
        self._cache: dict[tuple[str, int], Stage] = {}

    def stage(self, language_key: str, *, year: int | None = None, cursor: int | None = None) -> Stage:
        index = len(self.history) if cursor is None else cursor
        if type(index) is not int or not 0 <= index <= len(self.history):
            raise ValueError("History cursor out of range")
        if year is not None:
            if type(year) is not int:
                raise ValueError("Year must be an integer")
            index = next((n for n, r in enumerate(self.history[:index]) if r.year > year), index)
        cache_key = (language_key, index)
        if cache_key not in self._cache:
            steps = self._steps(language_key, index, set())
            self._cache[cache_key] = Stage(steps, _identity(steps))
        return self._cache[cache_key]

    def _steps(self, key: str, limit: int, visiting: set[str]) -> tuple[Step, ...]:
        if key not in self.languages or key in visiting:
            raise ValueError(f"Unknown language or circular ancestry: {key}")
        parent_limit = self.splits.get(key, 0)
        if key in self.splits and limit <= parent_limit:
            raise ValueError(f"Language {key} did not exist at the requested stage")
        language = self.languages[key]
        line: tuple[Step, ...] = ()
        if language.parent_key:
            line = self._steps(language.parent_key, parent_limit, visiting | {key})
        initial_cursor = parent_limit + 1 if key in self.splits else 0
        local = [_static(language, initial_cursor)]
        # An explicit .surface belongs to the output of its own static stage.
        # Older affixes cross those rules first and only then meet a new stem.
        if local[0].rules:
            local.append(Step(language, (), cursor=initial_cursor, authored_only=True))
        for index in range(initial_cursor, limit):
            event = self.history[index]
            if event.language_key != key:
                continue
            rule = event.to_rule_definition()
            local.append(Step(language, (rule,) if rule else (), event, index + 1))
        return line + tuple(local)
