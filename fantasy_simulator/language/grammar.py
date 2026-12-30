"""Deterministic authoring and simulation API for closed utterances."""

from __future__ import annotations

from copy import copy
from dataclasses import replace
from typing import TYPE_CHECKING, Mapping, Sequence

from . import features, morphology, syntax
from .chronology import Chronology, SoundEngine, Stage
from .forks import compile_forks
from .grammar_schema import MorphologyProfile, SyntaxProfile, UtteranceFrame
from .lexeme import Lexeme, Lexicon
from .loan_history import TEACHING
from .state import LanguageEvolutionRecord
from .utterance import GlossedToken, GlossedUtterance, GlossedWord

if TYPE_CHECKING:
    from ..content.setting_bundle import WorldDefinition


class LanguageGrammar:
    """A snapshot over an ordered history, not a source of simulation randomness."""

    def __init__(self, world_definition: WorldDefinition, history: Sequence[LanguageEvolutionRecord] = (),
                 *, engine: SoundEngine | None = None) -> None:
        if engine is None:
            from .engine import LanguageEngine
            new_engine = LanguageEngine(world_definition, evolution_history=history)
            definition = replace(world_definition, languages=list(new_engine.language_definitions))
            engine = new_engine
        else:
            forks = compile_forks(world_definition.languages, history)
            definition = (replace(world_definition, languages=[
                *world_definition.languages, *(fork.definition for fork in forks.values()),
            ]) if forks else world_definition)
        self.lexicon = Lexicon(definition, engine)
        self.frames = {f.frame_key: f for f in world_definition.utterance_frames}
        self.history = Chronology(self.lexicon.languages, history)
        self._paradigms: dict[str, morphology.Paradigm] = {}

    def retaining(self, limits: tuple[tuple[str, int], ...]) -> LanguageGrammar:
        """A local dictionary shares syntax, inflection and dates with the reference variety."""
        if not limits:
            return self
        local = copy(self)
        local.lexicon = self.lexicon.retaining(limits)
        return local

    def _paradigm(self, stage: Stage) -> morphology.Paradigm:
        if stage.stage_id not in self._paradigms:
            self._paradigms[stage.stage_id] = morphology.paradigm_at(self.lexicon, stage)
        return self._paradigms[stage.stage_id]

    def lexeme(self, language_key: str, root_key: str, *, year: int | None = None, cursor: int | None = None) -> Lexeme:
        stage = self.history.stage(language_key, year=year, cursor=cursor)
        return self.lexicon.lookup(stage, root_key)

    def morphology(self, language_key: str, *, year: int | None = None, cursor: int | None = None) -> MorphologyProfile:
        return self._paradigm(self.history.stage(language_key, year=year, cursor=cursor)).profile

    def syntax(self, language_key: str, *, year: int | None = None, cursor: int | None = None) -> SyntaxProfile:
        return syntax.syntax_at(self.history.stage(language_key, year=year, cursor=cursor))

    def bind_particle(
        self, language_key: str, marker: str, *, cursor: int | None = None,
    ) -> dict[str, str] | None:
        """Freeze a free particle's present pronunciation as a new affix."""
        stage = self.history.stage(language_key, cursor=cursor)
        paradigm = self._paradigm(stage)
        entry = next((m for m in paradigm.profile.morphemes if m.morpheme_key == marker), None)
        if not entry or not entry.form or entry.position not in {"particle_before", "particle_after"}:
            return None
        piece = morphology.Piece(marker, entry.form, marker, marker, paradigm.introduced[marker])
        token = morphology.realize(self.lexicon, stage, paradigm, [piece])
        position = "prefix" if entry.position == "particle_before" else "suffix"
        return {"morpheme_key": marker, "form": token.surface, "position": position}

    def inflect(self, language_key: str, root_key: str, markers: Sequence[str] = (), *,
                year: int | None = None, cursor: int | None = None) -> GlossedWord:
        stage = self.history.stage(language_key, year=year, cursor=cursor)
        return morphology.inflect(self.lexicon, stage, self._paradigm(stage), root_key, markers)

    def compound(self, language_key: str, modifier: str, head: str, *,
                 year: int | None = None, cursor: int | None = None) -> GlossedToken:
        stage = self.history.stage(language_key, year=year, cursor=cursor)
        return morphology.compound(self.lexicon, stage, self._paradigm(stage), modifier, head)

    def utterance(self, language_key: str, frame_key: str | UtteranceFrame, *, year: int,
                  cursor: int | None = None, bindings: Mapping[str, str] | None = None) -> GlossedUtterance:
        frame = frame_key if isinstance(frame_key, UtteranceFrame) else self.frames.get(frame_key)
        if frame is None:
            raise ValueError(f"Unknown utterance frame: {frame_key}")
        values = dict(bindings or {})
        expected = {role[1:] for role in frame.roles.values() if role.startswith("$")}
        if expected != values.keys():
            raise ValueError(f"Expected frame bindings: {sorted(expected)}")
        stage = self.history.stage(language_key, year=year, cursor=cursor)
        profile = self._paradigm(stage)
        tokens = []
        for word in syntax.linearize(frame, syntax.syntax_at(stage), values):
            if word.literal:
                part = (word.root,)
                tokens.append(GlossedToken(word.root, part, part, part, (word.literal,), part))
            else:
                tokens.extend(morphology.inflect(self.lexicon, stage, profile, word.root, word.features).tokens)
        return GlossedUtterance(language_key, frame.frame_key, year, tuple(tokens),
                                frame.translation_key or "utterance." + frame.frame_key, stage.stage_id, values)

    def borrowing(self, language_key: str, root_key: str, *, source_language: str, source_root: str,
                  year: int, overrides: Mapping[str, str] | None = None, cause_key: str = "",
                  cause_event_id: str = "", cursor: int | None = None,
                  source_cursor: int | None = None, source_limit: int | None = None) -> LanguageEvolutionRecord:
        """Use contemporary speech or the historical donor form attested by a tablet."""
        if (source_cursor is not None) != (cause_key == TEACHING):
            raise ValueError("A written source cursor requires a teaching event")
        self.history.stage(language_key, year=year, cursor=cursor)
        if source_cursor is not None:
            limit = len(self.history.history) if cursor is None else cursor
            if type(source_cursor) is not int or not 0 <= source_cursor <= limit:
                raise ValueError("Invalid written source cursor")
            if source_cursor and self.history.history[source_cursor - 1].year > year:
                raise ValueError("Borrowing cannot predate the source")
        prefix = cursor if source_cursor is None else source_cursor
        if source_limit is not None and (source_cursor is None or type(source_limit) is not int
                                         or not 0 <= source_limit < source_cursor):
            raise ValueError("Invalid written lexical limit")
        local = self if source_limit is None else self.retaining(((source_root, source_limit),))
        donor = local.lexeme(source_language, source_root, year=year, cursor=prefix)
        if root_key not in self.lexicon.roots or language_key not in self.lexicon.languages:
            raise ValueError("Unknown borrowing target")
        shape = features.adapt(donor.surface, self.lexicon.inventory(source_language),
                               self.lexicon.inventory(language_key), overrides)
        return LanguageEvolutionRecord(
            year, language_key, kind="borrowing", cause_key=cause_key, cause_event_id=cause_event_id,
            payload={"root_key": root_key, "form": shape, "source_language_key": source_language,
                     "source_root_key": source_root, "source_form": donor.surface, "source_stage_id": donor.stage_id,
                     **({"source_cursor": str(source_cursor)} if source_cursor is not None else {}),
                     **({"source_limit": str(source_limit)} if source_limit is not None else {})},
        )

    def distance(self, first: str, second: str, roots: Sequence[str] | None = None, *,
                 year: int | None = None, first_cursor: int | None = None) -> float:
        """Optionally compare a dated inscription to the reader's current vocabulary."""
        keys = tuple(roots) if roots is not None else tuple(sorted(self.lexicon.roots))
        if not keys:
            raise ValueError("Distance requires at least one semantic root")
        left = self.lexicon.inventory(first)
        right = self.lexicon.inventory(second)
        source = self.history.stage(first, year=year, cursor=first_cursor)
        reader = self.history.stage(second, year=year)
        return sum(features.distance(features.segments(self.lexicon.lookup(source, root).surface, left),
                                     features.segments(self.lexicon.lookup(reader, root).surface, right))
                   for root in keys) / len(keys)
