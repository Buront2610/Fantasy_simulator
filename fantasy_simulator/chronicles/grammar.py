"""Grammar and additional historical verbs for contemporary annals."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..i18n import tr_for_locale
from ..language.definitions import SemanticRootDefinition
from ..language.grammar import LanguageGrammar
from ..language.grammar_schema import UtteranceFrame
from .orthography import spell_names

if TYPE_CHECKING:
    from ..content.setting_bundle_schema import WorldDefinition
    from ..language.state import LanguageEvolutionRecord
    from ..world import World
    from .model import Tablet
    from ..language.utterance import GlossedUtterance


def _clause(key: str, verb: str, **roles: str) -> UtteranceFrame:
    return UtteranceFrame("annals_" + key, verb, roles, translation_key="chronicle.text." + key)


def _pair(key: str, verb: str) -> UtteranceFrame:
    return _clause(key, verb, agent="$first", patient="$second", place="$place", adposition="at")


def _dose(key: str, verb: str) -> UtteranceFrame:
    return _clause(key + "_dose", verb, agent="$first", patient="$second", place="$place", adposition="at",
                   instrument="remedy", instrument_adposition="with_tool")


def _road(key: str, verb: str) -> UtteranceFrame:
    return _clause(key, verb, theme="road", theme_gen="$here", place="$there", adposition="toward")


def _cargo(verb: str, goods: str) -> UtteranceFrame:
    key = f"{verb}_{goods}"
    return UtteranceFrame(
        "annals_" + key, verb,
        dict(agent="$person", agent_title="merchant", patient="load", patient_gen=goods,
             place="market", place_gen="$place", adposition="toward" if verb == "carry" else "at"),
        translation_key="chronicle.text." + key, plural=("patient",),
    )


_CLAUSES = (
    *(_cargo(verb, goods) for verb in ("carry", "give") for goods in ("salt", "iron", "bread")),
    _pair("challenge", "declare_war"),
    _pair("summons", "receive_war"),
    _pair("clash", "fight"),
    _pair("victory", "defeat"),
    _pair("loss", "fall_to"),
    _pair("peace", "end_war"),
    _pair("wedding", "wed"),
    _pair("rescue", "save"),
    _pair("survival", "saved_by"),
    _pair("treat", "give_remedy"),
    _pair("treated", "receive_remedy"),
    _pair("late", "reach_too_late"),
    _pair("waited", "miss_remedy"),
    _dose("treat", "give_remedy"),
    _dose("treated", "receive_remedy"),
    _dose("late", "reach_too_late"),
    _dose("waited", "miss_remedy"),
    _clause("arrival", "come", agent="$person", agent_title="traveller", place="$place", adposition="at"),
    _clause("arrival_quote", "come", agent="$person", agent_title="traveller", agent_quote="$word",
            place="$place", adposition="at"),
    _clause("birth", "be_born", theme="$person", place="$place", adposition="at"),
    _clause("death", "die", theme="$person", place="$place", adposition="at"),
    _road("closed", "close"),
    _road("open", "open"),
    _clause("repair", "repair", agent="$person", patient="road", patient_gen="$here",
            place="$there", adposition="toward"),
    _clause("reading", "read", agent="$person", patient="tablet", place="$findspot", adposition="from"),
    _clause("revive", "teach", agent="$person", patient="$form", patient_adj="old"),
    _clause("teach", "teach", agent="$person", patient="$form", place="$original", adposition="from"),
    _clause("recital", "recite", agent="$person", patient="$form"),
    _clause("rename", "become", theme="$old", patient="$new"),
    _clause("acquire", "take", agent="$ruler", patient="$place"),
    _clause("cede", "lose", agent="$ruler", patient="$place"),
)
FRAMES = {frame.frame_key: frame for frame in _CLAUSES}

# This register is local to the scribes. No changes to the campaign's authored
# roots, random draws, etymologies or the lexicon of a user-supplied setting.
_VERBS = (
    "declare_war", "receive_war", "defeat", "fall_to", "end_war", "wed",
    "saved_by", "be_born", "repair", "become", "lose", "fight",
    "give_remedy", "receive_remedy", "reach_too_late", "miss_remedy", "teach", "recite",
)


def _supplement(grammar: LanguageGrammar) -> LanguageGrammar:
    gloss = "chronicle.noun.tablet"
    grammar.lexicon.roots.setdefault("tablet", SemanticRootDefinition(
        "tablet", "tablet", tr_for_locale("en", gloss), tr_for_locale("ja", gloss), part_of_speech="noun",
    ))
    for key in _VERBS:
        gloss = "chronicle.verb." + key
        grammar.lexicon.roots.setdefault(key, SemanticRootDefinition(
            key, key, tr_for_locale("en", gloss), tr_for_locale("ja", gloss), part_of_speech="verb",
        ))
    return grammar


def scribal_grammar(world: World) -> LanguageGrammar:
    return _supplement(world.language_engine.grammar_at(world.language_evolution_history))


def proposed_grammar(definition: WorldDefinition, history: list[LanguageEvolutionRecord]) -> LanguageGrammar:
    return _supplement(LanguageGrammar(definition, history))


def bound_clause(grammar: LanguageGrammar, tablet: Tablet, year: int, *, modern: bool = False) -> GlossedUtterance:
    frame = FRAMES.get(tablet.frame_key)
    if frame is None:
        raise ValueError("Unknown tablet frame")
    if not modern:
        grammar = grammar.retaining(tablet.retained)
    return grammar.utterance(tablet.language_key, frame, year=year,
                             cursor=None if modern else tablet.cursor, bindings=dict(tablet.names))


def read_text(grammar: LanguageGrammar, tablet: Tablet, year: int, *, modern: bool = False) -> GlossedUtterance:
    return spell_names(grammar, bound_clause(grammar, tablet, year, modern=modern))
