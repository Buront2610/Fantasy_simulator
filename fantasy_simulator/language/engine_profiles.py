"""Profile and toponym helpers for :mod:`fantasy_simulator.language.engine`."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Dict, List, Sequence

from .definitions import LanguageDefinition, NamingRulesDefinition
from .forks import RuntimeFork
from .lexicon import LanguageLexiconGenerator
from .naming import LanguageNameGenerator, ToponymGenerationTrace, dedupe_preserve_order
from .schema import SoundChangeRuleDefinition


@dataclass(frozen=True)
class GeneratedLanguageProfile:
    language_key: str
    display_name: str
    lineage: List[str]
    lexicon: List[str]
    naming_rules: NamingRulesDefinition


class LanguageEngineProfileMixin:
    """Build and cache generated language profiles."""

    _language_index: Dict[str, LanguageDefinition]
    _forks: Dict[str, RuntimeFork]
    _split_rules: dict[str, tuple[SoundChangeRuleDefinition, ...]]
    _static_lexicons: Dict[str, List[str]]
    _profile_cache: Dict[str, GeneratedLanguageProfile]
    _toponym_cache: Dict[tuple[str, str, str], str]
    _lexicon_generator: LanguageLexiconGenerator
    _name_generator: LanguageNameGenerator

    if TYPE_CHECKING:
        def _lineage(self, language_key: str) -> List[LanguageDefinition]: ...
        def _runtime_rules(self, language_key: str) -> List[SoundChangeRuleDefinition]: ...
        def evolve_stage(self, language_key: str, text: str, rules: Sequence[SoundChangeRuleDefinition]) -> str: ...

        def _evolve_innovations(
            self, language_key: str, text: str, rules: Sequence[SoundChangeRuleDefinition],
        ) -> str: ...

    def describe_language_lineage(self, language_key: str) -> List[str]:
        return [stage.display_name for stage in self._lineage(language_key)]

    def profile(self, language_key: str) -> GeneratedLanguageProfile:
        cached = self._profile_cache.get(language_key)
        if cached is not None:
            return cached
        language = self._language_index[language_key]
        lineage = self.describe_language_lineage(language_key)
        lexicon = self._build_lexicon(language)
        naming_rules = self._build_naming_rules(language, lexicon)
        profile = GeneratedLanguageProfile(
            language_key=language.language_key,
            display_name=language.display_name,
            lineage=lineage,
            lexicon=lexicon,
            naming_rules=naming_rules,
        )
        self._profile_cache[language_key] = profile
        return profile

    def generate_toponym(
        self,
        language_key: str,
        *,
        seed_key: str,
        region_type: str = "",
    ) -> str:
        cache_key = (language_key, seed_key, region_type)
        cached = self._toponym_cache.get(cache_key)
        if cached is not None:
            return cached
        name = self.trace_toponym(language_key, seed_key=seed_key, region_type=region_type).surface
        self._toponym_cache[cache_key] = name
        return name

    def trace_toponym(
        self,
        language_key: str,
        *,
        seed_key: str,
        region_type: str = "",
    ) -> ToponymGenerationTrace:
        language = self._language_index[language_key]
        lexicon = [] if language.toponym_stems or language.name_stems else self._static_lexicon(language_key)
        trace = self._name_generator.trace_toponym(
            language_key, seed_key=seed_key, region_type=region_type, lexicon=lexicon,
        )
        surface = trace.surface
        for rule in self._runtime_rules(language_key):
            surface = self.evolve_toponym(language_key, surface, rule)
        return replace(trace, surface=surface)

    def evolve_toponym(self, language_key: str, surface: str, rule: SoundChangeRuleDefinition) -> str:
        """Keep a place identifiable even when a deletion would erase its whole name."""
        changed = self.evolve_stage(language_key, surface, (rule,))
        if not changed or changed == surface.lower():
            return surface
        return changed[:1].upper() + changed[1:]

    def _static_lexicon(self, language_key: str) -> List[str]:
        """Founding forms at the split, independent of later runtime changes."""
        cached = self._static_lexicons.get(language_key)
        if cached is None:
            language = self._language_index[language_key]
            parent_lexicon = self._static_lexicon(language.parent_key) if language.parent_key else ()
            if rules := self._split_rules.get(language_key):
                parent_lexicon = dedupe_preserve_order(
                    self._evolve_innovations(language.parent_key, form, rules) for form in parent_lexicon
                )
            if language_key in self._forks:
                cached = list(parent_lexicon)
            else:
                cached = self._lexicon_generator.build_lexicon(language, parent_lexicon=parent_lexicon)
            self._static_lexicons[language_key] = cached
        return cached

    def _build_lexicon(self, language: LanguageDefinition, limit: int | None = None) -> List[str]:
        key = language.language_key
        static_forms = self._static_lexicon(key)
        rules = self._runtime_rules(key)
        return dedupe_preserve_order(self._evolve_innovations(key, form, rules) for form in static_forms[:limit])

    def _build_naming_rules(self, language: LanguageDefinition, lexicon: List[str]) -> NamingRulesDefinition:
        return self._name_generator.build_naming_rules(language, lexicon)
