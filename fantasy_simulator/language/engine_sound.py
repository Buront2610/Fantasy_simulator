"""Sound-change helpers for :mod:`fantasy_simulator.language.engine`."""

from __future__ import annotations

from collections import OrderedDict
from typing import Dict, Iterator, List, Sequence

from .definitions import LanguageDefinition
from .forks import RuntimeFork
from .lexicon import DEFAULT_CONSONANTS, DEFAULT_VOWELS
from .phonology import FeatureSets, RuleTrace, build_segment_inventory, default_feature_sets, tokenize_sequence
from .schema import SoundChangeRuleDefinition
from .state import LanguageRuntimeState
from .surface import SurfaceFormEvolver


_FALLBACK_EVOLUTION_TARGETS: Dict[str, List[str]] = {
    "k": ["ch", "kh"],
    "kh": ["ch", "h"],
    "ch": ["sh", "s"],
    "g": ["gh", "y"],
    "gh": ["y", "w"],
    "t": ["th", "s"],
    "d": ["dh", "z"],
    "dh": ["z", "d"],
    "s": ["sh", "th"],
    "sh": ["s", "ch"],
    "th": ["s", "d"],
    "v": ["w", "f"],
    "r": ["rh", "l"],
    "rh": ["r", "l"],
    "a": ["ae", "e"],
    "e": ["ei", "i"],
    "ei": ["i", "e"],
    "i": ["ie", "e"],
    "ie": ["i", "ye"],
    "o": ["ou", "u"],
    "ou": ["u", "o"],
    "u": ["oo", "o"],
    "oo": ["u", "ou"],
    "ae": ["e", "ai"],
    "ai": ["e", "ae"],
    "ia": ["ya", "ie"],
    "ya": ["ia", "a"],
    "ea": ["e", "ia"],
}


def fallback_evolution_targets() -> Dict[str, List[str]]:
    """Expose fallback drift candidates from a single source of truth."""
    return {source: list(targets) for source, targets in _FALLBACK_EVOLUTION_TARGETS.items()}


StagePipelines = OrderedDict[tuple[SoundChangeRuleDefinition, ...], SurfaceFormEvolver]
_FEATURE_LISTS = {
    "front_vowel": "front_vowels",
    "back_vowel": "back_vowels",
    "liquid": "liquid_consonants",
    "nasal": "nasal_consonants",
    "stop": "stop_consonants",
    "fricative": "fricative_consonants",
}


class LanguageEngineSoundMixin:
    """Resolve inherited phonology and apply sound-change rules."""

    _language_index: Dict[str, LanguageDefinition]
    _forks: Dict[str, RuntimeFork]
    _runtime_states: Dict[str, LanguageRuntimeState]
    _stage_cache: Dict[str, StagePipelines]

    def evolve_surface_form(self, language_key: str, text: str) -> str:
        """Replay an ancestral input through the same stages as the dictionary."""
        for stage, rules in self._lineage_innovations(language_key):
            text = self._evolve_static_form(stage.language_key, text)
            text = self._evolve_innovations(stage.language_key, text, rules)
        return text

    def _evolve_innovations(
        self, language_key: str, text: str, rules: Sequence[SoundChangeRuleDefinition],
    ) -> str:
        # Each historical event reads the previous surface afresh. For example,
        # the result of e > i next to a can now contain a single declared ia.
        text = text.lower()
        for rule in rules:
            text = self.evolve_stage(language_key, text, (rule,))
        return text

    def evolve_stage(
        self,
        language_key: str,
        text: str,
        rules: Sequence[SoundChangeRuleDefinition],
    ) -> str:
        """Apply exactly the requested rules; never normalize away length or whitespace."""
        if not rules:
            return text.lower()
        return self._stage_pipeline(language_key, rules).evolve(text)

    def trace_stage(
        self, language_key: str, text: str, rules: Sequence[SoundChangeRuleDefinition],
    ) -> tuple[str, list[RuleTrace]]:
        rows: list[RuleTrace] = []
        surface = self._stage_pipeline(language_key, rules).evolve(text, trace=rows)
        return surface, rows

    def evolve_segments(
        self,
        language_key: str,
        segments: Sequence[str],
        rules: Sequence[SoundChangeRuleDefinition],
    ) -> tuple[str, ...]:
        """Evolve a joined word, preserving slots for deleted and zero morphemes."""
        if not rules:
            return tuple(part.lower() for part in segments)
        return self._stage_pipeline(language_key, rules).evolve_segments(segments)

    def _stage_pipeline(
        self, language_key: str, rules: Sequence[SoundChangeRuleDefinition],
    ) -> SurfaceFormEvolver:
        # The exact rule tuple (not only its length) separates alternative
        # histories and the candidate rules examined during a single year.
        stages = self._stage_cache.setdefault(language_key, OrderedDict())
        signature = tuple(rules)
        if signature in stages:
            stages.move_to_end(signature)
            return stages[signature]
        language = self._language_index[language_key]
        consonants = self._resolved_list(language, "consonants", DEFAULT_CONSONANTS)
        vowels = self._resolved_list(language, "vowels", DEFAULT_VOWELS)
        evolver = SurfaceFormEvolver(
            consonants=consonants,
            vowels=vowels,
            rules=signature,
            feature_sets=self._feature_sets(language, vowels=vowels, consonants=consonants, rules=signature),
        )
        if len(stages) >= 32:
            stages.popitem(last=False)
        stages[signature] = evolver
        return evolver

    def effective_sound_shift_map(self, language_key: str) -> Dict[str, str]:
        return {
            rule.source: rule.target
            for rule in self.effective_sound_change_rules(language_key, include_lineage=True)
            if rule.source and not rule.before and not rule.after and rule.position == "any"
        }

    def effective_sound_change_rules(
        self,
        language_key: str,
        *,
        include_lineage: bool = False,
    ) -> List[SoundChangeRuleDefinition]:
        """An ancestor contributes only its founding stage or the explicit split prefix."""
        if include_lineage:
            return [
                rule for stage, rules in self._lineage_innovations(language_key)
                for rule in (*self._static_rules(stage), *rules)
            ]
        return self._static_rules(self._language_index[language_key]) + self._runtime_rules(language_key)

    def _lineage_innovations(
        self, key: str,
    ) -> Iterator[tuple[LanguageDefinition, Sequence[SoundChangeRuleDefinition]]]:
        lineage = self._lineage(key)
        for stage, child in zip(lineage, lineage[1:]):
            fork = self._forks.get(child.language_key)
            yield stage, fork.parent_rules if fork else ()
        yield lineage[-1], self._runtime_rules(key)

    def _lineage(self, language_key: str) -> List[LanguageDefinition]:
        stages = [self._language_index[language_key]]
        while stages[-1].parent_key:
            stages.append(self._language_index[stages[-1].parent_key])
        return stages[::-1]

    def _evolve_static_form(self, language_key: str, text: str) -> str:
        return self.evolve_stage(language_key, text, self._static_rules(self._language_index[language_key]))

    def _runtime_rules(self, language_key: str) -> List[SoundChangeRuleDefinition]:
        state = self._runtime_states.get(language_key)
        return list(state.applied_rules) if state is not None else []

    @staticmethod
    def _static_rules(language: LanguageDefinition) -> List[SoundChangeRuleDefinition]:
        return [
            SoundChangeRuleDefinition(
                rule_key=f"legacy:{language.language_key}:{source}>{target}",
                source=source,
                target=target,
            )
            for source, target in language.sound_shifts.items()
            if source
        ] + list(language.sound_change_rules)

    def _feature_sets(
        self,
        language: LanguageDefinition,
        *,
        vowels: Sequence[str],
        consonants: Sequence[str],
        rules: Sequence[SoundChangeRuleDefinition] | None = None,
    ) -> FeatureSets:
        inventory = build_segment_inventory(vowels, consonants)
        if rules is None:
            rules = self.effective_sound_change_rules(language.language_key)
        # Recognize novel individual phones without promoting a rule's
        # arbitrary source/target string into the segment inventory.
        extra = {
            segment
            for rule in [*rules, *language.evolution_rule_pool]
            for spelling in (rule.source, rule.target)
            for segment in tokenize_sequence(spelling, inventory)
        }
        defaults = default_feature_sets(vowels=vowels, consonants=consonants, additional_segments=extra)
        features = dict(defaults)
        for category, attribute in _FEATURE_LISTS.items():
            owner = language
            group = "vowels" if category.endswith("vowel") else "consonants"
            while not getattr(owner, attribute) and not getattr(owner, group) and owner.parent_key:
                owner = self._language_index[owner.parent_key]
            authored = getattr(owner, attribute)
            if authored:
                features[category] = frozenset(value.lower() for value in authored)
        return features

    def _resolved_list(self, language: LanguageDefinition, attribute: str, default: List[str]) -> List[str]:
        values = list(getattr(language, attribute))
        if values:
            return values
        if language.parent_key:
            return self._resolved_list(self._language_index[language.parent_key], attribute, default)
        return list(default)
