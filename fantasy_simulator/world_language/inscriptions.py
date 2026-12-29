"""Stamp a record only when its cache is born. Reading never edits a ledger."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import TYPE_CHECKING, Mapping

from ..assets.ledger import AssetLedger
from ..assets.models import Artifact
from ..language.chronology import GENERATOR_VERSION
from ..language.grammar import LanguageGrammar
from ..language.utterance import GlossedUtterance
from .regional import language_at

if TYPE_CHECKING:
    from ..character import Character
    from ..content.setting_bundle_schema import WorldDefinition
    from ..world import World

WORD_SCORE = 35
FULL_TEXT_SCORE = 75


@dataclass(frozen=True)
class InscriptionReading:
    text: GlossedUtterance
    proficiency: int
    recognized_roots: frozenset[str] | None = None

    @property
    def words(self) -> frozenset[str]:
        if self.recognized_roots is not None:
            return self.recognized_roots
        return frozenset(root for token in self.text.tokens for root in token.root_keys if root.islower())

    def partial_gloss(self, locale: str) -> str:
        words = []
        for token in self.text.tokens:
            labels = token.glosses_ja if locale == "ja" else token.glosses
            words.append("-".join(
                label if key.islower() and (self.recognized_roots is None or key in self.recognized_roots) else "…"
                for key, label in zip(token.root_keys, labels)
            ))
        return " ".join(words)


def grammar_for(world: World) -> LanguageGrammar:
    return world.language_engine.grammar_at(world.language_evolution_history)


def _frame_key(site_id: str, region_type: str) -> str:
    if site_id == "loc_the_grey_pass":
        return "gate_closed"
    if "market" in site_id or region_type in ("town", "city", "village", "port"):
        return "market_record"
    if region_type in ("ruins", "dungeon", "cave"):
        return "epitaph_rest"
    if region_type in ("water", "river", "swamp", "coast"):
        return "river_record"
    return "keepers_oath"


def _reference(text: GlossedUtterance) -> str:
    evidence = json.dumps(text.to_dict(), sort_keys=True, ensure_ascii=False).encode("utf-8")
    fingerprint = sha256(evidence).hexdigest()[:16]
    return f"{text.stage_id}:{fingerprint}:{text.frame_key}"


def inscribe_new_caches(world: World, draft: AssetLedger) -> None:
    """Only write into an isolated draft, never an existing or loaded artifact."""
    sites = draft.seeded_sites - world.assets.seeded_sites
    if not sites:
        return
    definition = world.language_engine.world_definition
    if not definition.utterance_frames:
        return
    grammar = grammar_for(world)
    for site_id in sorted(sites):
        seed = definition.site_seed_by_id(site_id)
        if not seed or not seed.language_key:
            continue
        item = draft.artifacts[f"artifact:{site_id}:lore"]
        frame = _frame_key(site_id, seed.region_type)
        if seed.region_type == "mountain" and frame == "keepers_oath" and "road_closed" in grammar.frames:
            frame = "road_closed"
        if item.inscription or frame not in grammar.frames:
            continue
        # A custom frame may require authored names that a generated cache does not know.
        if any(root.startswith("$") for root in grammar.frames[frame].roles.values()):
            continue
        language = language_at(definition, grammar.history.history, site_id)
        text = grammar.utterance(language, frame, year=world.year)
        draft.artifacts[item.artifact_id] = replace(
            item, creation_year=text.year, inscription=text.surface,
            inscription_language=text.language_key, inscription_stage=_reference(text),
        )


def _recover(grammar: LanguageGrammar, item: Artifact) -> GlossedUtterance | None:
    if item.inscription_stage is None or not item.inscription_language or item.creation_year is None:
        return None
    parts = item.inscription_stage.split(":", 4)
    if len(parts) != 5 or parts[0] != f"g{GENERATOR_VERSION}" or not parts[1].isdigit():
        return None
    try:
        original = grammar.utterance(item.inscription_language, parts[4],
                                     year=item.creation_year, cursor=int(parts[1]))
        identity = ":".join(parts[:3])
        if identity != original.stage_id:
            stage = grammar.history.stage(item.inscription_language, year=item.creation_year, cursor=int(parts[1]))
            if not stage.matches(identity):
                return None
            original = replace(original, stage_id=identity)
    except ValueError:
        return None
    if original.surface != item.inscription or _reference(original) != item.inscription_stage:
        return None
    return original


def validate_inscription_transfer(world: World, definition: WorldDefinition, *, reset: bool) -> None:
    """Keep the text and meaning of verifiable finds through a setting edit."""
    items = [item for item in world.assets.artifacts.values() if item.inscription_stage]
    if not items:
        return
    current = grammar_for(world)
    proposed = LanguageGrammar(definition, () if reset else world.language_evolution_history)
    for item in items:
        # Imported and older texts can already be unverified. Their original
        # spelling remains available without requiring a generated translation.
        if _recover(current, item) is not None and _recover(proposed, item) is None:
            raise ValueError(f"Setting would invalidate inscription {item.artifact_id}")


def _construction(text: GlossedUtterance) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Word order, bound/free markers and their underlying forms, independent of regular sound shifts."""
    return tuple(tuple(
        (key, "" if key.islower() else form) for key, form in zip(token.root_keys, token.underlying)
    ) for token in text.tokens)


def _reading(
    grammar: LanguageGrammar, text: GlossedUtterance, known: Mapping[str, int], year: int,
    remembered: frozenset[str],
) -> InscriptionReading:
    direct = known.get(text.language_key, 0)
    if direct >= WORD_SCORE and grammar.history.stage(text.language_key, year=year).matches(text.stage_id):
        return InscriptionReading(text, direct)
    # Compare each old root to today's vocabulary, including that of the same language.
    cursor = int(text.stage_id.split(":")[1])
    roots = InscriptionReading(text, direct).words
    recognized = set(remembered & roots)
    best = max(min(WORD_SCORE - 1, direct), WORD_SCORE if recognized else 0)
    for key, score in known.items():
        native = key == text.language_key
        if score < (WORD_SCORE if native else 50) or key not in grammar.lexicon.languages:
            continue
        for root in roots:
            distance = grammar.distance(text.language_key, key, (root,), year=year, first_cursor=cursor)
            hint = round(score * (1 - distance))
            if hint >= WORD_SCORE:
                recognized.add(root)
                best = max(best, min(60, hint))
    if direct >= WORD_SCORE and recognized == roots:
        if direct < FULL_TEXT_SCORE:
            return InscriptionReading(text, direct)
        modern = grammar.utterance(text.language_key, text.frame_key, year=year,
                                   bindings=text.translation_params)
        if _construction(text) == _construction(modern):
            return InscriptionReading(text, direct)
    return InscriptionReading(text, best, frozenset(recognized))


def read_inscription(
    world: World, item: Artifact, known: Mapping[str, int], *, remembered: frozenset[str] = frozenset(),
) -> InscriptionReading | None:
    grammar = grammar_for(world)
    original = _recover(grammar, item)
    if original is None:
        return None
    return _reading(grammar, original, known, world.year, remembered)


@dataclass(frozen=True)
class InscriptionChange:
    year: int
    kind: str
    cause_event_id: str | None
    before: str
    after: str

    def to_dict(self) -> dict[str, str | int | None]:
        return {"year": self.year, "kind": self.kind, "cause_event_id": self.cause_event_id,
                "before": self.before, "after": self.after}


def compare_inscription(world: World, item: Artifact) -> tuple[str | None, tuple[InscriptionChange, ...]]:
    """Replay only changes to this sentence, starting just after the original was written."""
    grammar = grammar_for(world)
    previous = _recover(grammar, item)
    if previous is None:
        return None, ()
    changes = []
    start = int(previous.stage_id.split(":")[1])
    for index, event in enumerate(world.language_evolution_history[start:], start):
        if event.year > world.year:
            break
        if event.language_key != previous.language_key:
            continue
        current = grammar.utterance(previous.language_key, previous.frame_key, year=event.year,
                                    cursor=index + 1, bindings=previous.translation_params)
        if current.surface != previous.surface or _construction(previous) != _construction(current):
            changes.append(InscriptionChange(event.year, event.kind, event.cause_event_id or None,
                                             previous.surface, current.surface))
        previous = current
    return previous.surface, tuple(changes)


def modern_surface(world: World, item: Artifact) -> str | None:
    """A present-day rendering of the same frame. Never a replacement source."""
    grammar = grammar_for(world)
    original = _recover(grammar, item)
    if original is None:
        return None
    return grammar.utterance(original.language_key, original.frame_key, year=world.year,
                             bindings=original.translation_params).surface


class ReadingSession:
    """Share one snapshot across readers in a single query. Discard it before any action."""

    def __init__(self, world: World) -> None:
        self.year = world.year
        self.grammar = grammar_for(world)
        self.notes = [note for note in world.event_records if note.kind == "inscription_studied"]
        self.consultations = [note for note in world.event_records if note.kind == "archive_consulted"]
        self._originals: dict[Artifact, GlossedUtterance | None] = {}

    def learned_words(self, item: Artifact, reader: Character) -> frozenset[str]:
        """Words witnessed directly or in an archived reading of this particular source."""
        taught = frozenset(
            note.render_params["taught_root"] for note in self.notes
            if reader.char_id in note.secondary_actor_ids and note.render_params["artifact_id"] == item.artifact_id
        )
        taught |= frozenset(
            entry.render_params["taught_root"] for entry in self.consultations
            if entry.primary_actor_id == reader.char_id and entry.render_params["artifact_id"] == item.artifact_id
            and entry.render_params["taught_root"] is not None
        )
        recorded = frozenset(
            word for note in self.notes
            if note.primary_actor_id == reader.char_id and note.render_params["artifact_id"] == item.artifact_id
            for word in note.render_params["words"]
        )
        return taught | recorded

    def known_words(self, item: Artifact, reader: Character) -> frozenset[str]:
        reading = self.read(item, reader)
        return reading.words if reading else self.learned_words(item, reader)

    def read(self, item: Artifact, reader: Character) -> InscriptionReading | None:
        if item not in self._originals:
            self._originals[item] = _recover(self.grammar, item)
        text = self._originals[item]
        if text is None:
            return None
        reading = _reading(self.grammar, text, reader.known_languages, self.year, self.learned_words(item, reader))
        if reading.proficiency >= FULL_TEXT_SCORE:
            return reading

        # The author can recognize a construction they translated on this very copy.
        # Even knowing every root from another person's lessons is not such a record.
        direct = reader.known_languages.get(reading.text.language_key, 0)
        if direct >= FULL_TEXT_SCORE and any(
            note.primary_actor_id == reader.char_id
            and note.render_params["artifact_id"] == item.artifact_id
            and note.render_params["proficiency"] >= FULL_TEXT_SCORE
            and note.render_params["original"] == reading.text.to_dict()
            for note in self.notes
        ):
            return InscriptionReading(reading.text, direct)
        return reading


def learned_words(world: World, item: Artifact, reader: Character) -> frozenset[str]:
    return ReadingSession(world).learned_words(item, reader)


def reading_for(world: World, item: Artifact, reader: Character) -> InscriptionReading | None:
    """A lesson follows the person, but is evidence only for the particular source."""
    return ReadingSession(world).read(item, reader)
