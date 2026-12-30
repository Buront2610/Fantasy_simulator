"""Check the evidence needed to replay each prefix of a language history."""

from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

from .forks import validate_branch_dates
from .grammar import LanguageGrammar
from .grammar_schema import require_key
from .loan_history import TEACHING, donor_word
from .state import LanguageEvolutionRecord, LanguageRuntimeState, validate_sound_keys

if TYPE_CHECKING:
    from ..content.setting_bundle import WorldDefinition


def _lesson_fields(data: dict[str, str]) -> set[str]:
    fields = {"source_cursor"}
    if "source_limit" in data:
        fields.add("source_limit")
    if "taught_at" in data:
        require_key(data["taught_at"], "lesson site")
        fields.add("taught_at")
        if "previous_limit" in data:
            fields.add("previous_limit")
    return fields


def _validate_lexeme(grammar: LanguageGrammar, record: LanguageEvolutionRecord, index: int) -> None:
    data = record.payload
    root = require_key(data.get("root_key"), "root_key")
    form = require_key(data.get("form"), "form")
    if root not in grammar.lexicon.roots or any(c.isspace() or c == "+" for c in form) or not form.isprintable():
        raise ValueError(f"Invalid lexical change for {root}")
    fields = {"root_key", "form"}
    source = {"source_language_key", "source_root_key", "source_stage_id", "source_form"}
    if record.kind == "lexical":
        if "origin_kind" in data:
            require_key(data["origin_kind"], "origin_kind")
            fields.add("origin_kind")
        if "modifier" in data or "head" in data:
            modifier = require_key(data.get("modifier"), "compound modifier")
            head = require_key(data.get("head"), "compound head")
            if (data.get("origin_kind") != "compound" or root in (modifier, head)
                    or form != grammar.compound(record.language_key, modifier, head, cursor=index).surface):
                raise ValueError("Invalid compound source or form")
            fields.update(("modifier", "head"))
        if data.keys() == fields:
            return
    if record.cause_key == TEACHING:
        source.update(_lesson_fields(data))
    if data.keys() != fields | source:
        raise ValueError("Invalid lexical source fields")
    donor_word(grammar, record, index)


def validate_language_history(
    definition: WorldDefinition, history: Sequence[LanguageEvolutionRecord], year: int,
) -> LanguageGrammar | None:
    """Return the grammar built during validation, if the log needed one."""
    if not history:
        return None
    for record in history:
        record.validate()
    if all(record.kind == "sound" for record in history):
        # Legacy callers can import dated sound events ahead of the calendar.
        # The original clock contract still applies to these sound-only saves.
        validate_branch_dates(history)
        validate_sound_keys(history)
        languages = {language.language_key for language in definition.languages}
        if any(record.language_key not in languages for record in history):
            raise ValueError("Unknown language in language history")
        return None

    validate_branch_dates(history, year)
    grammar = LanguageGrammar(definition, history)
    for index, record in enumerate(history):
        key = record.language_key
        if record.kind == "split":
            grammar.history.stage(key, cursor=index + 1)
        elif record.kind == "syntax":
            grammar.syntax(key, cursor=index + 1)
        elif record.kind == "morphology":
            grammar.morphology(key, cursor=index + 1)
        elif record.kind in ("borrowing", "lexical"):
            _validate_lexeme(grammar, record, index)
    return grammar


def validate_cached_languages(definition: WorldDefinition, states: dict[str, LanguageRuntimeState]) -> None:
    """Check identities only when an old save has no authoritative history."""
    known = {language.language_key for language in definition.languages}
    for key, state in states.items():
        if key not in known or key != state.language_key:
            raise ValueError(f"Invalid language_key in language_runtime_states: {key}")
        seen: set[str] = set()
        for rule in state.applied_rules:
            if rule.rule_key and rule.rule_key in seen:
                raise ValueError(f"Duplicate sound rule_key in {key}: {rule.rule_key}")
            seen.add(rule.rule_key)
