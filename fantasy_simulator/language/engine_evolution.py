"""Runtime evolution helpers for :mod:`fantasy_simulator.language.engine`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Sequence

from .definitions import LanguageDefinition
from .engine_profiles import GeneratedLanguageProfile
from .engine_sound import StagePipelines
from .evolution import LanguageEvolutionPlanner, MAX_EVOLUTION_SAMPLES
from .forks import RuntimeFork, is_registration
from .naming import shorten_stem
from .schema import SoundChangeRuleDefinition
from .state import LanguageEvolutionRecord, LanguageRuntimeState


class LanguageEngineEvolutionMixin:
    """Expose runtime-state snapshots and language evolution operations."""

    _runtime_states: Dict[str, LanguageRuntimeState]
    _forks: Dict[str, RuntimeFork]
    _language_index: Dict[str, LanguageDefinition]
    _evolution_planner: LanguageEvolutionPlanner
    _profile_cache: Dict[str, GeneratedLanguageProfile]
    _toponym_cache: Dict[tuple[str, str, str], str]
    _stage_cache: Dict[str, StagePipelines]
    _static_lexicons: Dict[str, List[str]]

    if TYPE_CHECKING:
        def _build_lexicon(self, language: LanguageDefinition, limit: int | None = None) -> List[str]: ...

    def runtime_state(self, language_key: str) -> LanguageRuntimeState:
        state = self._runtime_states.get(language_key)
        if state is None:
            state = LanguageRuntimeState(language_key=language_key)
            self._runtime_states[language_key] = state
        return state

    def runtime_states_snapshot(self) -> Dict[str, LanguageRuntimeState]:
        return {
            key: LanguageRuntimeState.from_dict(state.to_dict())
            for key, state in self._runtime_states.items()
            if state != LanguageRuntimeState(language_key=key)
        }

    def invalidate_caches(self, language_key: str | None = None) -> None:
        """Evict only affected profiles and names after a runtime innovation."""
        if language_key is None:
            self._profile_cache.clear()
            self._toponym_cache.clear()
            self._static_lexicons.clear()
            self._stage_cache.clear()
            return
        affected = {language_key}
        frontier = {language_key}
        while frontier:
            frontier = {
                key for key, language in self._language_index.items()
                if language.parent_key in frontier and key not in affected and key not in self._forks
            }
            affected.update(frontier)
        for key in affected:
            self._profile_cache.pop(key, None)
        for name_key in list(self._toponym_cache):
            if name_key[0] in affected:
                del self._toponym_cache[name_key]
        # Static split forms and pipelines keyed by the exact rule tuple
        # remain valid; neither contains a reference to the current history.

    def available_evolution_rules(self, language_key: str) -> List[SoundChangeRuleDefinition]:
        return self._evolution_planner.available_evolution_rules(language_key)

    def derive_evolution_record(
        self,
        language_key: str,
        *,
        year: int,
        evolution_history: Sequence[LanguageEvolutionRecord],
        cause_key: str = "",
    ) -> LanguageEvolutionRecord | None:
        language = self._language_index.get(language_key)
        fork = self._forks.get(language_key)
        if language is None or (fork is not None and year < fork.year):
            return None
        if fork is not None:
            # Other languages' later records cannot change this branch's RNG.
            evolution_history = [record for record in evolution_history if record.language_key == language_key]
        elif self._forks:
            # Registering or evolving a daughter cannot change the old languages' RNG either.
            evolution_history = [record for record in evolution_history if record.language_key not in self._forks]
        sample = self._build_lexicon(language, limit=MAX_EVOLUTION_SAMPLES)
        runtime_state = self.runtime_state(language_key)
        return self._evolution_planner.derive_evolution_record(
            language_key,
            year=year,
            evolution_history=evolution_history,
            lexicon=sample,
            runtime_state=runtime_state,
            cause_key=cause_key,
        )

    def _apply_to_runtime(self, record: LanguageEvolutionRecord) -> bool:
        if is_registration(record):
            return False
        if record.language_key not in self._language_index:
            raise ValueError(f"Unknown language in language history: {record.language_key}")
        return self.runtime_state(record.language_key).apply_record(record)

    def apply_evolution_record(self, record: LanguageEvolutionRecord) -> bool:
        changed = self._apply_to_runtime(record)
        if changed:
            self.invalidate_caches(record.language_key)
        return changed

    @staticmethod
    def shorten_stem(value: str, max_length: int = 4) -> str:
        cleaned = "".join(char for char in value.lower() if char.isalpha())
        return shorten_stem(cleaned, max_length=max_length)
