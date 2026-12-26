"""Tokenization and conditional, chronological sound change helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from types import MappingProxyType
from typing import AbstractSet, Iterable, List, Mapping, Sequence

from .schema import SoundChangeRuleDefinition


FeatureSets = Mapping[str, AbstractSet[str]]
_FRONT = frozenset({"e", "i", "y", "ae", "ie", "ei", "ea", "ia", "ai"})
_BACK = frozenset({"a", "o", "u", "ou", "oo", "au"})
_CONSONANT_CLASSES = {
    "liquid": frozenset({"l", "r", "rh"}),
    "nasal": frozenset({"m", "n", "ng"}),
    "stop": frozenset({"p", "b", "t", "d", "k", "g", "q", "c"}),
    "fricative": frozenset({"f", "v", "s", "z", "sh", "th", "dh", "gh", "h", "ch", "kh"}),
}
_CONSONANTS = frozenset({"w", "j", "x", "qu", "ts"}).union(*_CONSONANT_CLASSES.values())


def build_segment_inventory(*segment_groups: Iterable[str]) -> List[str]:
    segments: List[str] = []
    seen: set[str] = set()
    for group in segment_groups:
        for raw_segment in group:
            segment = str(raw_segment).lower()
            if not segment or segment in seen:
                continue
            seen.add(segment)
            segments.append(segment)
    segments.sort(key=len, reverse=True)
    return segments


def tokenize_sequence(text: str, inventory: Sequence[str]) -> List[str]:
    lowered = text.lower()
    tokens: List[str] = []
    index = 0
    while index < len(lowered):
        matched = ""
        for segment in inventory:
            if lowered.startswith(segment, index):
                matched = segment
                break
        if matched:
            tokens.append(matched)
            index += len(matched)
        else:
            tokens.append(lowered[index])
            index += 1
    return tokens


def untokenize(tokens: Sequence[str]) -> str:
    return "".join(tokens)


def _matches_descriptor(token: str | None, descriptor: str, feature_sets: FeatureSets) -> bool:
    if descriptor in {"", "any"}:
        return True
    if descriptor == "boundary":
        return token is None
    return token is not None and descriptor in feature_sets and token in feature_sets[descriptor]


def _matches_position(position: str, *, start: int, end: int, token_count: int) -> bool:
    if position == "any":
        return True
    if position == "initial":
        return start == 0
    if position == "final":
        return end == token_count
    if position == "medial":
        return start > 0 and end < token_count
    return False


@lru_cache(maxsize=2048)
def _rule_segments(text: str, inventory: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(tokenize_sequence(text, inventory))


@dataclass
class RuleTrace:
    """Indices are in this rule's input, before any replacements or deletions."""

    rule_key: str
    input_segments: tuple[str, ...]
    output_segments: tuple[str, ...] = ()
    matched_sites: list[int] = field(default_factory=list)
    blocked_sites: list[tuple[int, str]] = field(default_factory=list)

    @property
    def reason(self) -> str:
        if self.matched_sites:
            return "applied" if self.input_segments != self.output_segments else "identity"
        return "conditions_not_met" if self.blocked_sites else "source_absent"


def _matches_environment(
    rule: SoundChangeRuleDefinition, tokens: tuple[str, ...], start: int, end: int,
    features: FeatureSets, trace: RuleTrace | None,
) -> bool:
    if not _matches_position(rule.position, start=start, end=end, token_count=len(tokens)):
        reason = "position"
    elif not _matches_descriptor(tokens[start - 1] if start else None, rule.before, features):
        reason = "before"
    elif not _matches_descriptor(tokens[end] if end < len(tokens) else None, rule.after, features):
        reason = "after"
    else:
        if trace is not None:
            trace.matched_sites.append(start)
        return True
    if trace is not None:
        trace.blocked_sites.append((start, reason))
    return False


def _apply_rule_once(
    tokens: tuple[str, ...],
    *,
    rule: SoundChangeRuleDefinition,
    inventory: tuple[str, ...],
    feature_sets: FeatureSets,
    owners: list[tuple[int, ...]] | None = None,
    trace: RuleTrace | None = None,
) -> tuple[str, ...]:
    source_tokens = _rule_segments(rule.source, inventory)
    if not source_tokens or source_tokens[0] not in tokens:
        return tokens
    target_tokens = _rule_segments(rule.target, inventory)
    if target_tokens == source_tokens and trace is None:
        return tokens
    transformed: List[str] = []
    transformed_owners: list[tuple[int, ...]] = []
    index = 0
    while index < len(tokens):
        end = index + len(source_tokens)
        if tokens[index:end] == source_tokens and _matches_environment(rule, tokens, index, end, feature_sets, trace):
            transformed.extend(target_tokens)
            if owners is not None:
                # A fusion belongs to the first morpheme it consumed.
                origin = owners[index][0]
                transformed_owners.extend((origin,) * len(token) for token in target_tokens)
            index = end
            continue
        transformed.append(tokens[index])
        if owners is not None:
            transformed_owners.append(owners[index])
        index += 1
    if owners is not None:
        owners[:] = transformed_owners
    return tuple(transformed)


def apply_sound_change_rules(
    text: str,
    *,
    rules: Sequence[SoundChangeRuleDefinition],
    inventory: Sequence[str],
    feature_sets: FeatureSets,
    max_passes: int = 1,
    trace: list[RuleTrace] | None = None,
) -> str:
    """Apply each historical change once; later outputs cannot feed earlier changes.

    The old pass limit is accepted for callers that supplied it explicitly, but
    positive limits never re-run the chronology. One rule reads its own input,
    not the output it is currently writing.
    """
    if not rules or max_passes <= 0:
        return text.lower()
    segments = tuple(inventory)
    tokens = tuple(tokenize_sequence(text, segments))
    for rule in rules:
        row = RuleTrace(rule.rule_key, tokens) if trace is not None else None
        tokens = _apply_rule_once(tokens, rule=rule, inventory=segments, feature_sets=feature_sets, trace=row)
        if trace is not None and row is not None:
            row.output_segments = tokens
            trace.append(row)
    return untokenize(tokens)


def apply_segmented_rules(
    morphemes: Sequence[str],
    *,
    rules: Sequence[SoundChangeRuleDefinition],
    inventory: Sequence[str],
    feature_sets: FeatureSets,
) -> tuple[str, ...]:
    """Change one word, projecting the surviving letters to their morphemes.

    Ownership is tracked per character within a token: a declared digraph may
    straddle an input boundary without merging those morphemes unless rewritten.
    An elided morpheme keeps an empty slot for its gloss.
    """
    parts = tuple(part.lower() for part in morphemes)
    segments = tuple(inventory)
    tokens = tuple(tokenize_sequence("".join(parts), segments))
    indices = tuple(index for index, part in enumerate(parts) for _ in part)
    owners: list[tuple[int, ...]] = []
    offset = 0
    for token in tokens:
        owners.append(indices[offset:offset + len(token)])
        offset += len(token)
    for rule in rules:
        tokens = _apply_rule_once(tokens, rule=rule, inventory=segments, feature_sets=feature_sets, owners=owners)
    result = [""] * len(parts)
    for token, attribution in zip(tokens, owners):
        for letter, owner in zip(token, attribution):
            result[owner] += letter
    return tuple(result)


@lru_cache(maxsize=256)
def _feature_sets_for_inventory(
    vowels: frozenset[str],
    consonants: frozenset[str],
    additional: frozenset[str],
) -> FeatureSets:
    # Whole phonemes only: /th/ does not inherit /t/'s class, and /qu/ is not /u/.
    extra = additional - vowels - consonants
    vowels = vowels | (extra & (_FRONT | _BACK))
    consonants = consonants | (extra & _CONSONANTS)
    return MappingProxyType({
        "vowel": vowels,
        "front_vowel": vowels & _FRONT,
        "back_vowel": vowels & _BACK,
        "consonant": consonants,
        **{label: consonants & hints for label, hints in _CONSONANT_CLASSES.items()},
    })


def default_feature_sets(
    *,
    vowels: Sequence[str],
    consonants: Sequence[str],
    additional_segments: Iterable[str] = (),
) -> FeatureSets:
    """Share immutable inventories, never mutable per-language overrides."""
    return _feature_sets_for_inventory(
        frozenset(value.lower() for value in vowels if value),
        frozenset(value.lower() for value in consonants if value),
        frozenset(value.lower() for value in additional_segments if value),
    )
