"""Surface-form phonology service."""

from __future__ import annotations

from typing import Sequence

from .phonology import FeatureSets, RuleTrace, apply_segmented_rules, apply_sound_change_rules, build_segment_inventory
from .schema import SoundChangeRuleDefinition


class SurfaceFormEvolver:
    """A single language stage and its bounded, lazy surface-form cache."""

    def __init__(
        self,
        *,
        consonants: Sequence[str],
        vowels: Sequence[str],
        rules: Sequence[SoundChangeRuleDefinition],
        feature_sets: FeatureSets,
    ) -> None:
        self._rules = tuple(rules)
        # A rule can describe a sequence. Adding it here as a new phoneme
        # would silently change the tokenization of every *earlier* rule.
        self._inventory = tuple(build_segment_inventory(consonants, vowels))
        self._feature_sets = feature_sets
        self._forms: dict[str, str] = {}

    def evolve(self, text: str, *, trace: list[RuleTrace] | None = None) -> str:
        cached = self._forms.get(text)
        if trace is None and cached is not None:
            return cached
        surface = apply_sound_change_rules(
            text,
            rules=self._rules,
            inventory=self._inventory,
            feature_sets=self._feature_sets,
            trace=trace,
        )
        if trace is not None:
            return surface
        if len(self._forms) >= 512:
            self._forms.pop(next(iter(self._forms)))
        self._forms[text] = surface
        return surface

    def evolve_segments(self, segments: Sequence[str]) -> tuple[str, ...]:
        return apply_segmented_rules(
            segments,
            rules=self._rules,
            inventory=self._inventory,
            feature_sets=self._feature_sets,
        )
