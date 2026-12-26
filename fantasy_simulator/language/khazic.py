"""Optional Grey Pass dialect study; never rewrites a campaign's authored Khazic."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from .definitions import LanguageDefinition, LanguageRootRealization
from .grammar import LanguageGrammar
from .grammar_schema import MorphemeDefinition, MorphologyProfile, SyntaxProfile
from .state import LanguageEvolutionRecord

if TYPE_CHECKING:
    from ..content.setting_bundle import WorldDefinition

RIDGE = "khazic_ridge"
VALLEY = "khazic_valley"


def _study_world(world: WorldDefinition) -> WorldDefinition:
    khazic = next((item for item in world.languages if item.language_key == "khazic"), None)
    if khazic is None:
        raise ValueError("The Grey Pass dialect study needs Khazic")
    morphology = MorphologyProfile("agglutinative", (
        MorphemeDefinition("PL", "number", "in"),
        MorphemeDefinition("ACC", "case", "ma"),
        MorphemeDefinition("PST", "tense", "ta", applies_to="verb"),
    ))
    base = replace(khazic, morphology=morphology, syntax=SyntaxProfile())
    dialects = [
        LanguageDefinition(RIDGE, "Ridge Khazic", parent_key="khazic", consonants=[*base.consonants, "v", "h"]),
        LanguageDefinition(VALLEY, "Valley Khazic", parent_key="khazic", consonants=[*base.consonants, "w", "p"]),
    ]
    languages = [lang for lang in world.languages if lang.language_key not in ("khazic", RIDGE, VALLEY)]
    overrides = {"guard": "tala", "open": "taki", "close": "katu", "merchant": "zumik",
                 "toll": "grim", "pay": "mira", "at": "ki"}
    words = [word for word in world.language_root_realizations
             if word.language_key != "khazic" or word.root_key not in overrides]
    words.extend(LanguageRootRealization("khazic", root, surface) for root, surface in overrides.items())
    return replace(world, languages=[*languages, base, *dialects], language_root_realizations=words)


def pass_grammar(world_definition: WorldDefinition, *, base_year: int = 1000) -> LanguageGrammar:
    """Replay the dated fork, retaining a late loan outside the older final-r change."""
    world = _study_world(world_definition)
    changes = [
        LanguageEvolutionRecord(base_year, key, kind="split", payload={"parent_key": "khazic"})
        for key in (RIDGE, VALLEY)
    ]
    for delta, key, source, target, position in (
        (40, RIDGE, "k", "h", "initial"), (40, VALLEY, "k", "g", "initial"),
        (60, RIDGE, "b", "v", "initial"), (60, VALLEY, "b", "p", "initial"),
        (90, VALLEY, "r", "l", "final"),
    ):
        changes.append(LanguageEvolutionRecord(base_year + delta, key, source, target, rule_position=position))
    changes.extend([
        LanguageEvolutionRecord(base_year + 90, RIDGE, "t", "d", rule_before="vowel", rule_after="vowel"),
        LanguageEvolutionRecord(base_year + 95, VALLEY, kind="syntax",
                                payload={"parameter": "clause_order", "value": "SVO"}),
    ])
    study = LanguageGrammar(world, changes)
    changes.append(study.borrowing(
        VALLEY, "toll_gate", source_language=RIDGE, source_root="gate", year=base_year + 110,
        overrides={"v": "w"}, cause_key="trade", cause_event_id="pass:toll-register",
    ))
    return LanguageGrammar(world, changes)
