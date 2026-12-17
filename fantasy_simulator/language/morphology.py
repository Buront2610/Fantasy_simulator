"""Chronological inflection with explicit morpheme birth dates and seams."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Mapping, Sequence

from .chronology import Stage
from .grammar_schema import MorphemeDefinition, MorphologyProfile
from .lexeme import Lexicon
from .naming import stable_seed
from .schema import SoundChangeRuleDefinition
from .utterance import GlossedToken, GlossedWord

_MARKERS = (
    ("PL", "number", "noun"), ("ACC", "case", "noun"), ("GEN", "case", "noun"),
    ("PST", "tense", "verb"), ("FUT", "tense", "verb"),
    ("AGENT", "derivation", "verb"), ("PLACE", "derivation", "noun"),
)


@dataclass(frozen=True)
class Piece:
    key: str
    form: str
    gloss: str
    gloss_ja: str
    introduced: int


@dataclass(frozen=True)
class Paradigm:
    profile: MorphologyProfile
    introduced: Mapping[str, int]
    seams: tuple[tuple[SoundChangeRuleDefinition, ...], ...]


def _generate(lexicon: Lexicon, key: str) -> MorphologyProfile:
    rng = random.Random(stable_seed(key, "morphology"))
    isolating = rng.random() < 0.35
    position = rng.choice(("particle_before", "particle_after")) if isolating else rng.choice(("prefix", "suffix"))
    inventory = lexicon.inventory(key)
    entries = tuple(MorphemeDefinition(
        code, category, inventory.coin(key, "morpheme", code, short=True),
        "suffix" if category == "derivation" else position, pos,
    ) for code, category, pos in _MARKERS)
    return MorphologyProfile("isolating" if isolating else "agglutinative", entries, rng.choice(("initial", "final")))


def paradigm_at(lexicon: Lexicon, stage: Stage) -> Paradigm:
    profile = _generate(lexicon, stage.steps[0].key)
    origins: dict[str, int] = {}
    seams: list[tuple[SoundChangeRuleDefinition, ...]] = []
    for index, step in enumerate(stage.steps):
        if not step.authored_only and step.change is None and (index == 0 or step.language.morphology is not None):
            profile = step.language.morphology or profile
            origins = {m.morpheme_key: index for m in profile.morphemes}
        elif step.change is not None and step.change.kind == "morphology":
            data = step.change.payload
            old = {m.morpheme_key: m for m in profile.morphemes}
            key = data["morpheme_key"]
            if key in old:
                entry = MorphemeDefinition.from_dict({**vars(old[key]), **data})
            else:
                entry = MorphemeDefinition.from_dict(data)
            old[key], origins[key] = entry, index
            profile = replace(profile, morphemes=tuple(old.values()))
        seams.append(profile.boundary_rules)
    return Paradigm(profile, origins, tuple(seams))


def _join(parts: list[str], start: int, end: int, rules: Sequence[SoundChangeRuleDefinition],
          born: Sequence[int], step: int) -> None:
    # Only a newly made seam can undergo a synchronic join. Never re-run a
    # joining rule simply because an unrelated historical change was recorded.
    for at in range(start + 1, end):
        if step not in (born[at - 1], born[at]):
            continue
        for rule in rules:
            left, right = rule.source.split("+")
            if parts[at - 1].endswith(left) and parts[at].startswith(right):
                head, _, tail = rule.target.partition("+")
                parts[at - 1] = parts[at - 1][:-len(left)] + head
                parts[at] = tail + parts[at][len(right):]


def _groups(born: Sequence[int], step: int) -> list[tuple[int, int]]:
    groups: list[tuple[int, int]] = []
    start = None
    for cursor, origin in enumerate(born):
        if origin <= step and start is None:
            start = cursor
        if origin > step and start is not None:
            groups.append((start, cursor))
            start = None
    if start is not None:
        groups.append((start, len(born)))
    return groups


def realize(lexicon: Lexicon, stage: Stage, paradigm: Paradigm, pieces: Sequence[Piece]) -> GlossedToken:
    """Join before the first applicable sound change; no backdating of loans."""
    parts = [piece.form for piece in pieces]
    born = [piece.introduced for piece in pieces]
    for index, step in enumerate(stage.steps):
        for start, end in _groups(born, index):
            if paradigm.seams[index]:
                _join(parts, start, end, paradigm.seams[index], born, index)
            if step.rules:
                parts[start:end] = lexicon.engine.evolve_segments(step.key, parts[start:end], step.rules)
    return GlossedToken(
        "".join(parts), tuple(p or "Ø" for p in parts), tuple(p.gloss for p in pieces),
        tuple(p.gloss_ja for p in pieces), tuple(p.key for p in pieces), tuple(p.form or "Ø" for p in pieces),
    )


def stem(lexicon: Lexicon, stage: Stage, key: str) -> Piece:
    word = lexicon.lookup(stage, key)
    root = lexicon.roots[key]
    return Piece(key, word.underlying, root.gloss_en, root.gloss_ja or root.gloss_en, word.introduced)


def _markers(profile: MorphologyProfile, pos: str, requested: Sequence[str]) -> list[MorphemeDefinition]:
    indexed = {m.morpheme_key: m for m in profile.morphemes}
    valid = {code: (category, part) for code, category, part in _MARKERS}
    seen: set[str] = set()
    result: list[MorphemeDefinition] = []
    for code in requested:
        marker = indexed.get(code)
        if marker is None:
            if code not in valid:
                raise ValueError(f"Unknown marker {code}")
            category, part = valid[code]
            if category == "derivation":
                raise ValueError(f"Derivation is unavailable: {code}")
        else:
            category, part = marker.category, marker.applies_to
            result.append(marker)
        if category in seen or part != pos:
            raise ValueError(f"Incompatible marker {code} for {pos}")
        seen.add(category)
        if category == "derivation":
            pos = "noun"
    return result


def inflect(lexicon: Lexicon, stage: Stage, paradigm: Paradigm, key: str,
            features: Sequence[str]) -> GlossedWord:
    head = [stem(lexicon, stage, key)]
    before: list[list[Piece]] = []
    after: list[list[Piece]] = []
    markers = _markers(paradigm.profile, lexicon.roots[key].part_of_speech, features)
    for marker in markers:
        name = marker.morpheme_key
        piece = Piece(name, marker.form, name, name, paradigm.introduced[name])
        if marker.position == "prefix":
            head.insert(0, piece)
        elif marker.position == "suffix":
            head.append(piece)
        elif marker.form and marker.position == "particle_before":
            before.insert(0, [piece])
        elif marker.form:
            after.append([piece])
    return GlossedWord(tuple(realize(lexicon, stage, paradigm, group) for group in [*before, head, *after]))


def compound(lexicon: Lexicon, stage: Stage, paradigm: Paradigm, modifier: str, head: str) -> GlossedToken:
    keys = (head, modifier) if paradigm.profile.compound_head == "initial" else (modifier, head)
    return realize(lexicon, stage, paradigm, [stem(lexicon, stage, key) for key in keys])
