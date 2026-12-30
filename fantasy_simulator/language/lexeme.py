"""Semantic roots are keyed by identity, never by spelling or pool position."""

from __future__ import annotations

from copy import copy
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Mapping

from .definitions import LanguageDefinition, SemanticRootDefinition
from .chronology import SoundEngine, Stage, Step
from .lexicon import DEFAULT_CONSONANTS, DEFAULT_TEMPLATES, DEFAULT_VOWELS
from .naming import stable_seed

if TYPE_CHECKING:
    from ..content.setting_bundle import WorldDefinition


class DeletedRoot(ValueError):
    """The sound rules erased every segment of a dictionary entry."""


@dataclass(frozen=True)
class Inventory:
    consonants: tuple[str, ...]
    vowels: tuple[str, ...]
    templates: tuple[str, ...]

    def coin(self, language: str, kind: str, key: str, *, short: bool = False) -> str:
        rng = random.Random(stable_seed(language, kind, key))
        count = 1 if short else rng.choice((1, 2, 2))
        choices = {"C": self.consonants, "V": self.vowels}
        chunks: list[str] = []
        for _ in range(count):
            template = rng.choice(self.templates)
            chunks.extend(rng.choice(choices[symbol]) for symbol in template)
        return "".join(chunks)


@dataclass(frozen=True)
class Lexeme:
    language_key: str
    root_key: str
    part_of_speech: str
    underlying: str
    origin_kind: str
    etymon: tuple[str, str] | None
    stage_forms: tuple[tuple[str, str], ...]
    introduced: int
    stage_id: str
    source_stage_id: str = ""

    @property
    def surface(self) -> str:
        return self.stage_forms[-1][1]


@dataclass(frozen=True)
class _Source:
    introduced: int
    form: str
    origin: str
    etymon: tuple[str, str] | None = None
    source_stage: str = ""


class Lexicon:
    """Compute words on demand and keep homonyms as separate entries."""

    def __init__(self, world: WorldDefinition, engine: SoundEngine) -> None:
        self.engine = engine
        self.languages = {language.language_key: language for language in world.languages}
        self.roots = {root.root_key: root for root in world.semantic_roots}
        self.authored = {(row.language_key, row.root_key): row.surface for row in world.language_root_realizations}
        self._cache: dict[tuple[str, str], Lexeme] = {}
        self._inventories: dict[str, Inventory] = {}
        self._limits: dict[str, int] = {}

    def retaining(self, limits: tuple[tuple[str, int], ...]) -> Lexicon:
        """Retain older entries while still applying *all* later sound rules."""
        local = copy(self)
        local._limits = dict(limits)
        local._cache = {}
        return local

    def inventory(self, key: str) -> Inventory:
        if key not in self._inventories:
            language = self.languages[key]
            parent = self.inventory(language.parent_key) if language.parent_key else None
            self._inventories[key] = _inherited_inventory(language, parent)
        return self._inventories[key]

    def lookup(self, stage: Stage, root_key: str) -> Lexeme:
        if root_key not in self.roots:
            raise ValueError(f"Unknown semantic root: {root_key}")
        identity = stage.stage_id, root_key
        if identity not in self._cache:
            self._cache[identity] = self._derive(stage, self.roots[root_key])
        return self._cache[identity]

    def _source(self, stage: Stage, key: str) -> _Source:
        for index in range(len(stage.steps) - 1, -1, -1):
            step = stage.steps[index]
            if step.change is None and not step.rules:
                authored = self.authored.get((step.key, key))
                if authored is not None:
                    return _Source(index, authored, "authored")
            if step.change is not None and _replaces(step, key) and step.cursor <= self._limits.get(key, step.cursor):
                data = step.change.payload
                origin = "borrowed" if step.change.kind == "borrowing" else data.get("origin_kind", "coined")
                return _Source(index, data["form"], origin, _etymon(data), data.get("source_stage_id", ""))
        first = stage.steps[0].key
        return _Source(0, self.inventory(first).coin(first, "lexeme", key), "coined")

    def _derive(self, stage: Stage, root: SemanticRootDefinition) -> Lexeme:
        forms: list[tuple[str, str]] = []
        source = self._source(stage, root.root_key)
        surface = source.form
        origin, etymon = source.origin, source.etymon
        for step in stage.steps[source.introduced:]:
            if step.rules:
                surface = self.engine.evolve_stage(step.key, surface, step.rules)
            if not surface:
                raise DeletedRoot(f"Phonology deleted complete root {step.key}/{root.root_key}")
            if not forms or step.rules or forms[-1][0] != step.key:
                forms.append((step.key, surface))
        if stage.steps[source.introduced].key != stage.key:
            origin = "inherited"
            etymon = (stage.steps[-1].language.parent_key, root.root_key)
        return Lexeme(stage.key, root.root_key, root.part_of_speech, source.form, origin, etymon,
                      tuple(forms), source.introduced, stage.stage_id, source.source_stage)


def _replaces(step: Step, root: str) -> bool:
    change = step.change
    return (change is not None and change.kind in ("lexical", "borrowing")
            and change.payload.get("root_key") == root)


def _etymon(data: Mapping[str, str]) -> tuple[str, str] | None:
    if "source_language_key" not in data:
        return None
    return data["source_language_key"], data["source_root_key"]


def _inherited_inventory(language: LanguageDefinition, parent: Inventory | None) -> Inventory:
    return Inventory(
        tuple(language.consonants or (parent.consonants if parent else DEFAULT_CONSONANTS)),
        tuple(language.vowels or (parent.vowels if parent else DEFAULT_VOWELS)),
        tuple(language.syllable_templates or (parent.templates if parent else DEFAULT_TEMPLATES)),
    )
