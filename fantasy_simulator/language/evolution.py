"""Language evolution planning service."""

from __future__ import annotations

import random
from typing import Callable, Dict, List, Mapping, Sequence

from .definitions import LanguageDefinition
from .laws import law_candidates_for_cause, lexical_bias_for_cause
from .naming import shorten_stem, stable_seed
from .presets import PRESET_EVOLUTION_RULES
from .schema import SoundChangeRuleDefinition
from .state import LanguageEvolutionRecord, LanguageRuntimeState


MAX_EVOLUTION_SAMPLES = 32


class LanguageEvolutionPlanner:
    """Derive deterministic historical sound-change records."""

    def __init__(
        self,
        language_index: Mapping[str, LanguageDefinition],
        *,
        fallback_targets: Mapping[str, Sequence[str]],
        evolve_innovations: Callable[[str, str, Sequence[SoundChangeRuleDefinition]], str],
        effective_sound_shift_map: Callable[[str], Dict[str, str]],
        resolved_list: Callable[[LanguageDefinition, str, List[str]], List[str]],
        default_consonants: List[str],
        default_vowels: List[str],
    ) -> None:
        self._language_index = language_index
        self._fallback_targets = {
            source: list(targets) for source, targets in fallback_targets.items()
        }
        self._evolve_innovations = evolve_innovations
        self._effective_sound_shift_map = effective_sound_shift_map
        self._resolved_list = resolved_list
        self._default_consonants = list(default_consonants)
        self._default_vowels = list(default_vowels)

    def available_evolution_rules(self, language_key: str) -> List[SoundChangeRuleDefinition]:
        language = self._language_index[language_key]
        inherited: List[SoundChangeRuleDefinition] = []
        if language.parent_key:
            inherited.extend(self.available_evolution_rules(language.parent_key))
        explicit = inherited + list(language.evolution_rule_pool)
        preset_rules: List[SoundChangeRuleDefinition] = []
        for tag in language.inspiration_tags:
            preset_rules.extend(PRESET_EVOLUTION_RULES.get(tag, []))
        return explicit + preset_rules

    def derive_evolution_record(
        self,
        language_key: str,
        *,
        year: int,
        evolution_history: Sequence[LanguageEvolutionRecord],
        lexicon: Sequence[str],
        runtime_state: LanguageRuntimeState,
        cause_key: str = "",
    ) -> LanguageEvolutionRecord | None:
        language = self._language_index.get(language_key)
        if language is None:
            return None
        # Grammar and loans have independent clocks. They cannot reseed sound laws.
        evolution_history = [item for item in evolution_history if item.kind == "sound"]
        rng = random.Random(stable_seed(language_key, str(year), str(len(evolution_history))))
        sample_forms = lexicon[:MAX_EVOLUTION_SAMPLES]
        selected_rule = _select_evolution_rule(
            self,
            language,
            language_key=language_key,
            cause_key=cause_key,
            evolution_history=evolution_history,
            rng=rng,
            sample_forms=sample_forms,
            applied_rules=runtime_state.applied_rules,
        )
        if selected_rule is None:
            return None

        added_name_stem = self._derive_name_stem(
            language,
            lexicon=lexicon,
            runtime_state=runtime_state,
            cause_key=cause_key,
        )
        added_toponym_suffix = self._derive_toponym_suffix(
            language,
            lexicon=lexicon,
            runtime_state=runtime_state,
            cause_key=cause_key,
        )

        return LanguageEvolutionRecord(
            year=year,
            language_key=language_key,
            source_token=selected_rule.source,
            target_token=selected_rule.target,
            added_name_stem=added_name_stem,
            added_toponym_suffix=added_toponym_suffix,
            rule_key=selected_rule.rule_key,
            rule_before=selected_rule.before,
            rule_after=selected_rule.after,
            rule_position=selected_rule.position,
            rule_description=selected_rule.description,
        )

    def _derive_name_stem(
        self,
        language: LanguageDefinition,
        *,
        lexicon: Sequence[str],
        runtime_state: LanguageRuntimeState,
        cause_key: str = "",
    ) -> str:
        biased_stem, _ = lexical_bias_for_cause(cause_key)
        material = [biased_stem, *language.name_stems]
        candidates = [self._evolve_innovations(language.language_key, value, runtime_state.applied_rules)
                      for value in material if value]
        for surface in [*candidates, *lexicon]:
            candidate = shorten_stem(surface, max_length=4)
            if candidate and candidate not in runtime_state.derived_name_stems and candidate not in language.name_stems:
                return candidate
        return ""

    def _derive_toponym_suffix(
        self,
        language: LanguageDefinition,
        *,
        lexicon: Sequence[str],
        runtime_state: LanguageRuntimeState,
        cause_key: str = "",
    ) -> str:
        _, biased_suffix = lexical_bias_for_cause(cause_key)
        material = [biased_suffix, *(language.toponym_suffixes or language.surname_suffixes)]
        candidates = [self._evolve_innovations(language.language_key, value, runtime_state.applied_rules)
                      for value in material if value]
        for surface in [*candidates, *lexicon]:
            candidate = shorten_stem(surface, max_length=4)
            if (
                candidate
                and len(candidate) >= 2
                and candidate not in runtime_state.derived_toponym_suffixes
                and candidate not in language.toponym_suffixes
            ):
                return candidate
        return ""

    def _select_productive_rule(
        self,
        language_key: str,
        rules: Sequence[SoundChangeRuleDefinition],
        *,
        rng: random.Random,
        sample_forms: Sequence[str],
    ) -> SoundChangeRuleDefinition | None:
        candidates = list(rules)
        while candidates:
            # Draw from the same discrete distribution without materializing
            # a list of length sum(weights) supplied by external bundles.
            draw = rng.randrange(sum(max(1, rule.weight) for rule in candidates))
            for candidate in candidates:
                draw -= max(1, candidate.weight)
                if draw < 0:
                    break
            candidates = [rule for rule in candidates if rule.rule_key != candidate.rule_key]
            if self._rule_changes_any_form(language_key, candidate, sample_forms):
                return candidate
        return None

    def _fallback_evolution_rule(
        self,
        language: LanguageDefinition,
        sample_forms: Sequence[str],
        rng: random.Random,
    ) -> SoundChangeRuleDefinition | None:
        # A generic fallback may merge two phones already present in
        # this language. Only authored, preset and event laws can innovate
        # new phones; otherwise e->ei / i->ie can grow without bound.
        inventory = list(dict.fromkeys(
            self._resolved_list(language, "consonants", self._default_consonants)
            + self._resolved_list(language, "vowels", self._default_vowels)
        ))
        effective_map = self._effective_sound_shift_map(language.language_key)
        candidates = [
            SoundChangeRuleDefinition(
                rule_key=f"fallback:{language.language_key}:{source}>{target}",
                source=source, target=target, description="Fallback phonological drift.",
            )
            for source in inventory for target in self._fallback_targets.get(source, ())
            if target in inventory and source not in effective_map
        ]
        return self._select_productive_rule(language.language_key, candidates, rng=rng, sample_forms=sample_forms)

    def _rule_changes_any_form(
        self,
        language_key: str,
        rule: SoundChangeRuleDefinition,
        sample_forms: Sequence[str],
    ) -> bool:
        # The sample already represents the present language. Only the
        # proposed innovation can operate on it, never the entire history.
        return any(
            self._evolve_innovations(language_key, form, (rule,)) != form
            for form in sample_forms[:MAX_EVOLUTION_SAMPLES]
            if rule.source.lower() in form
        )


def _select_evolution_rule(
    planner: "LanguageEvolutionPlanner",
    language: LanguageDefinition,
    *,
    language_key: str,
    cause_key: str,
    evolution_history: Sequence[LanguageEvolutionRecord],
    rng: random.Random,
    sample_forms: Sequence[str],
    applied_rules: Sequence[SoundChangeRuleDefinition],
) -> SoundChangeRuleDefinition | None:
    applied_rule_keys = {
        record.rule_key
        for record in evolution_history
        if record.language_key == language_key and record.rule_key
    }
    law_candidates = law_candidates_for_cause(
        language,
        cause_key=cause_key,
        sequence_index=len(evolution_history),
    )
    # Event law IDs include a sequence number. Compare their actual
    # environments so a new blockade cannot turn t into tssss indefinitely.
    prior_changes = {
        (rule.source, rule.target, rule.position, rule.before, rule.after) for rule in applied_rules
    }
    selected_rule = planner._select_productive_rule(
        language_key,
        [
            rule for rule in law_candidates if rule.source and rule.rule_key not in applied_rule_keys
            and (rule.source, rule.target, rule.position, rule.before, rule.after) not in prior_changes
        ],
        rng=rng,
        sample_forms=sample_forms,
    )
    if selected_rule is not None:
        return selected_rule
    explicit_candidates = [
        rule
        for rule in planner.available_evolution_rules(language_key)
        if rule.source and rule.rule_key not in applied_rule_keys
    ]
    selected_rule = planner._select_productive_rule(
        language_key,
        explicit_candidates,
        rng=rng,
        sample_forms=sample_forms,
    )
    if selected_rule is not None:
        return selected_rule
    return planner._fallback_evolution_rule(language, sample_forms, rng)
