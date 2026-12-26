"""Language generation service with structured phonology and runtime evolution."""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Mapping, Sequence

from .chronology import inherited_sound_rules
from .definitions import LanguageDefinition, NamingRulesDefinition
from .engine_evolution import LanguageEngineEvolutionMixin
from .engine_profiles import GeneratedLanguageProfile, LanguageEngineProfileMixin
from .engine_sound import (
    _FALLBACK_EVOLUTION_TARGETS,
    LanguageEngineSoundMixin,
    StagePipelines,
    fallback_evolution_targets as _fallback_evolution_targets,
)
from .evolution import LanguageEvolutionPlanner
from .forks import compile_forks, registration_keys
from .lexicon import DEFAULT_CONSONANTS, DEFAULT_VOWELS, LanguageLexiconGenerator
from .naming import LanguageNameGenerator
from .resolver import LanguageResolver
from .state import LanguageEvolutionRecord, LanguageRuntimeState
from .grammar import LanguageGrammar

if TYPE_CHECKING:
    from ..content.setting_bundle import WorldDefinition


def fallback_evolution_targets() -> Dict[str, list[str]]:
    """Expose fallback drift candidates from the historical engine import path."""
    return _fallback_evolution_targets()


class LanguageEngine(
    LanguageEngineEvolutionMixin,
    LanguageEngineProfileMixin,
    LanguageEngineSoundMixin,
):
    """Generate deterministic naming pools from a world's language tree."""

    def __init__(
        self,
        world_definition: WorldDefinition,
        *,
        runtime_states: Mapping[str, LanguageRuntimeState] | None = None,
        evolution_history: Sequence[LanguageEvolutionRecord] = (),
    ) -> None:
        self.world_definition = world_definition
        self._language_index = {
            language.language_key: language
            for language in world_definition.languages
        }
        self._forks = compile_forks(world_definition.languages, evolution_history)
        self._language_index.update((key, fork.definition) for key, fork in self._forks.items())
        self._split_rules = inherited_sound_rules(self._language_index, evolution_history)
        # An explicit live state is already at the requested cursor. For a
        # history-only reconstruction, fold once before any profiles exist.
        self._runtime_states = dict(runtime_states or {})
        if runtime_states is None:
            for record in evolution_history:
                self._apply_to_runtime(record)
        self._resolver = LanguageResolver(world_definition, self._language_index)
        self._name_generator = LanguageNameGenerator(
            self._language_index,
            runtime_state=self.runtime_state,
            inherited_surname_suffixes={key: fork.surname_suffixes for key, fork in self._forks.items()},
        )
        self._lexicon_generator = LanguageLexiconGenerator(
            evolve_surface_form=self._evolve_static_form,
            resolved_list=self._resolved_list,
        )
        self._evolution_planner = LanguageEvolutionPlanner(
            self._language_index,
            fallback_targets=_FALLBACK_EVOLUTION_TARGETS,
            evolve_innovations=self._evolve_innovations,
            effective_sound_shift_map=self.effective_sound_shift_map,
            resolved_list=self._resolved_list,
            default_consonants=DEFAULT_CONSONANTS,
            default_vowels=DEFAULT_VOWELS,
        )
        self._stage_cache: Dict[str, StagePipelines] = {}
        self._static_lexicons: Dict[str, list[str]] = {}
        self._profile_cache: Dict[str, GeneratedLanguageProfile] = {}
        self._toponym_cache: Dict[tuple[str, str, str], str] = {}

    def grammar_at(self, history: Sequence[LanguageEvolutionRecord]) -> LanguageGrammar:
        """Build a language snapshot from history rather than mutable name caches."""
        # Historical and alternative snapshots must derive their own roster.
        engine = None if registration_keys(history) else self
        return LanguageGrammar(self.world_definition, history=history, engine=engine)

    @property
    def language_definitions(self) -> tuple[LanguageDefinition, ...]:
        return tuple(self._language_index.values())

    def evolution_origin_year(self, language_key: str, default: int) -> int:
        fork = self._forks.get(language_key)
        return default if fork is None else fork.year

    def has_languages(self) -> bool:
        return bool(self._language_index)

    def resolve_language(
        self,
        *,
        race: str | None = None,
        tribe: str | None = None,
        region: str | None = None,
    ) -> LanguageDefinition | None:
        return self._resolver.resolve_language(race=race, tribe=tribe, region=region)

    def naming_rules_for_identity(
        self,
        *,
        race: str | None = None,
        tribe: str | None = None,
        region: str | None = None,
    ) -> NamingRulesDefinition | None:
        language = self.resolve_language(race=race, tribe=tribe, region=region)
        if language is None:
            return None
        return self.profile(language.language_key).naming_rules
