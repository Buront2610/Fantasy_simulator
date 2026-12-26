"""Runtime registrations are projections of an append-only language history."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise
from typing import Mapping, Sequence

from .definitions import LanguageDefinition
from .naming import dedupe_preserve_order
from .schema import SoundChangeRuleDefinition
from .state import LanguageEvolutionRecord, LanguageRuntimeState, validate_sound_keys

_REGISTRATION_FIELDS = {"parent_key", "display_name", "evolution_interval_years"}
_LANGUAGE_KEY = re.compile(r"[a-z][a-z0-9_]{0,63}")


@dataclass(frozen=True)
class RuntimeFork:
    """A child's local definition and the parent's local state at their parting."""

    definition: LanguageDefinition
    year: int
    parent_rules: tuple[SoundChangeRuleDefinition, ...]
    surname_suffixes: tuple[str, ...]


def is_registration(record: LanguageEvolutionRecord) -> bool:
    # The earlier authoring-only split form names a language already in the bundle.
    return record.kind == "split" and record.payload.keys() != {"parent_key"}


def registration_keys(history: Sequence[LanguageEvolutionRecord]) -> set[str]:
    return {record.language_key for record in history if is_registration(record)}


def create_registration(
    parent: LanguageDefinition, language_key: str, display_name: str, year: int,
    interval: int | None,
) -> LanguageEvolutionRecord:
    if not isinstance(language_key, str) or _LANGUAGE_KEY.fullmatch(language_key) is None:
        raise ValueError(f"Invalid daughter language key: {language_key}")
    interval = parent.evolution_interval_years if interval is None else interval
    if type(interval) is not int or interval < 0 or interval > 999999:
        raise ValueError("Evolution interval must be a whole number from 0 to 999999")
    return LanguageEvolutionRecord(
        year, language_key, kind="split", cause_key="runtime_split",
        payload={"parent_key": parent.language_key, "display_name": display_name,
                 "evolution_interval_years": str(interval)},
    )


def _register(
    record: LanguageEvolutionRecord, languages: Mapping[str, LanguageDefinition],
    states: Mapping[str, LanguageRuntimeState], forks: Mapping[str, RuntimeFork],
) -> RuntimeFork:
    key, data = record.language_key, record.payload
    if data.keys() != _REGISTRATION_FIELDS:
        raise ValueError(f"Invalid runtime split fields: {key}")
    if not isinstance(key, str) or _LANGUAGE_KEY.fullmatch(key) is None or key in languages:
        raise ValueError(f"Invalid or duplicate daughter language key: {key}")
    name = data["display_name"]
    if not name or name != name.strip() or len(name) > 80 or not all(c.isprintable() for c in name):
        raise ValueError("Daughter language display name must be 1–80 printable characters")
    parent_key = data["parent_key"]
    if parent_key not in languages:
        raise ValueError(f"Unknown parent language at split: {parent_key}")
    interval = data["evolution_interval_years"]
    if not re.fullmatch(r"0|[1-9][0-9]{0,5}", interval):
        raise ValueError(f"Invalid evolution interval for {key}")
    parent = languages[parent_key]
    state = states.get(parent_key, LanguageRuntimeState(parent_key))
    earlier = forks[parent_key].surname_suffixes if parent_key in forks else ()
    return RuntimeFork(
        LanguageDefinition(
            key, name, parent_key=parent_key, family_key=parent.family_key,
            lexicon_size=parent.lexicon_size, evolution_interval_years=int(interval),
            seed_syllables=list(parent.seed_syllables),
            name_stems=dedupe_preserve_order([*parent.name_stems, *state.derived_name_stems]),
            toponym_stems=list(parent.toponym_stems),
        ),
        record.year, tuple(state.applied_rules),
        tuple(dedupe_preserve_order([*earlier, *state.derived_toponym_suffixes])),
    )


def validate_branch_dates(history: Sequence[LanguageEvolutionRecord], year: int | None = None) -> None:
    """Branches depend on an ordered history and cannot reference the future."""
    if any(first.year > second.year for first, second in pairwise(history)):
        raise ValueError("Language changes require chronological history")
    if year is not None and history and history[-1].year > year:
        raise ValueError("Runtime language history contains future changes")


def compile_forks(
    definitions: Sequence[LanguageDefinition], history: Sequence[LanguageEvolutionRecord],
) -> dict[str, RuntimeFork]:
    """Replay only prefixes; later mutations of parent state cannot enter a fork."""
    validate_sound_keys(history)
    keys = registration_keys(history)
    if not keys:
        return {}
    validate_branch_dates(history)
    languages = {language.language_key: language for language in definitions}
    authored_splits = {event.language_key: i for i, event in enumerate(history)
                       if event.kind == "split" and not is_registration(event)}
    states: dict[str, LanguageRuntimeState] = {}
    forks: dict[str, RuntimeFork] = {}
    for index, event in enumerate(history):
        key = event.language_key
        if is_registration(event):
            if authored_splits.get(event.payload.get("parent_key", ""), -1) >= index:
                raise ValueError(f"Parent language does not yet exist at split: {key}")
            fork = _register(event, languages, states, forks)
            languages[key], forks[key] = fork.definition, fork
        elif key in keys and key not in forks:
            raise ValueError(f"Change predates split: {key}")
        elif key in languages:
            states.setdefault(key, LanguageRuntimeState(key)).apply_record(event)
    return forks
