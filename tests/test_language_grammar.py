"""Golden author examples and invariants independent of the naming pools."""

import json
import random
from dataclasses import replace

import pytest
from hypothesis import given, settings, strategies as st

from fantasy_simulator.content.__main__ import main
from fantasy_simulator.content.setting_bundle import (
    LanguageDefinition, LanguageRootRealization, SemanticRootDefinition, WorldDefinition, default_aethoria_bundle,
)
from fantasy_simulator.language.grammar import LanguageGrammar
from fantasy_simulator.language.grammar_schema import (
    ORDERS, MorphemeDefinition, MorphologyProfile, SyntaxProfile, UtteranceFrame,
)
from fantasy_simulator.language.khazic import RIDGE, VALLEY, pass_grammar
from fantasy_simulator.language.schema import SoundChangeRuleDefinition
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.language.utterance import GlossedUtterance


# The author's independent HTML trial, 24 frames × 3 historical stages.
GOLDEN = [
    ("1|old|gate|close", ("talain kaz barma katuta", "talain haz varma haduda", "talain gatuta gaz parma")),
    ("1|dark|gate|close", ("talain grim barma katuta", "talain grim varma haduda", "talain gatuta grim parma")),
    ("1|sacred|gate|close", ("talain thor barma katuta", "talain thor varma haduda", "talain gatuta thol parma")),
    ("0|old|gate|close", ("tala kaz barma katuta", "tala haz varma haduda", "tala gatuta gaz parma")),
    ("0|dark|gate|close", ("tala grim barma katuta", "tala grim varma haduda", "tala gatuta grim parma")),
    ("0|sacred|gate|close", ("tala thor barma katuta", "tala thor varma haduda", "tala gatuta thol parma")),
    ("1|old|gate|open", ("talain kaz barma takita", "talain haz varma takida", "talain takita gaz parma")),
    ("1|dark|gate|open", ("talain grim barma takita", "talain grim varma takida", "talain takita grim parma")),
    ("1|sacred|gate|open", ("talain thor barma takita", "talain thor varma takida", "talain takita thol parma")),
    ("0|old|gate|open", ("tala kaz barma takita", "tala haz varma takida", "tala takita gaz parma")),
    ("0|dark|gate|open", ("tala grim barma takita", "tala grim varma takida", "tala takita grim parma")),
    ("0|sacred|gate|open", ("tala thor barma takita", "tala thor varma takida", "tala takita thol parma")),
    ("1|old|pass|close", ("talain kaz karma katuta", "talain haz harma haduda", "talain gatuta gaz garma")),
    ("1|dark|pass|close", ("talain grim karma katuta", "talain grim harma haduda", "talain gatuta grim garma")),
    ("1|sacred|pass|close", ("talain thor karma katuta", "talain thor harma haduda", "talain gatuta thol garma")),
    ("0|old|pass|close", ("tala kaz karma katuta", "tala haz harma haduda", "tala gatuta gaz garma")),
    ("0|dark|pass|close", ("tala grim karma katuta", "tala grim harma haduda", "tala gatuta grim garma")),
    ("0|sacred|pass|close", ("tala thor karma katuta", "tala thor harma haduda", "tala gatuta thol garma")),
    ("1|old|pass|open", ("talain kaz karma takita", "talain haz harma takida", "talain takita gaz garma")),
    ("1|dark|pass|open", ("talain grim karma takita", "talain grim harma takida", "talain takita grim garma")),
    ("1|sacred|pass|open", ("talain thor karma takita", "talain thor harma takida", "talain takita thol garma")),
    ("0|old|pass|open", ("tala kaz karma takita", "tala haz harma takida", "tala takita gaz garma")),
    ("0|dark|pass|open", ("tala grim karma takita", "tala grim harma takida", "tala takita grim garma")),
    ("0|sacred|pass|open", ("tala thor karma takita", "tala thor harma takida", "tala takita thol garma")),
]


@pytest.fixture(scope="module")
def study():
    return pass_grammar(default_aethoria_bundle().world_definition)


@pytest.mark.parametrize("selection,expected", GOLDEN)
def test_dialect_experiment_matches_author_trial(study, selection, expected):
    number, adj, obj, verb = selection.split("|")
    frame = UtteranceFrame("test", verb, {"agent": "guard", "patient_adj": adj, "patient": obj},
                           plural=("agent",) if number == "1" else ())
    for (lang, year), surface in zip((("khazic", 1000), (RIDGE, 1100), (VALLEY, 1100)), expected):
        text = study.utterance(lang, frame, year=year)
        assert text.surface == surface
        assert GlossedUtterance.from_dict(json.loads(json.dumps(text.to_dict()))) == text


def test_loan_is_a_dated_form_not_a_pointer_or_retroactive_rule(study):
    assert study.lexeme(VALLEY, "gate", year=1089).surface == "par"
    assert study.lexeme(VALLEY, "gate", year=1090).surface == "pal"
    assert study.inflect(VALLEY, "gate", ("ACC",), year=1100).tokens[0].segments == ("par", "ma")
    assert study.lexeme(VALLEY, "toll_gate", year=1109).origin_kind != "borrowed"
    loan = study.lexeme(VALLEY, "toll_gate", year=1110)
    assert loan.surface == "war" and loan.etymon == (RIDGE, "gate")
    assert loan.source_stage_id == study.lexeme(RIDGE, "gate", year=1110).stage_id
    assert study.history.history[-1].payload["source_form"] == "var"
    assert study.utterance(VALLEY, "toll_paid", year=1110).translation("ja") == "商人は関所で通行税を払った。"


def test_all_roots_and_frames_are_stable_with_no_global_random_draws():
    world = default_aethoria_bundle().world_definition
    state = random.getstate()
    grammar = LanguageGrammar(world)
    more = SemanticRootDefinition("extra", "extra", "extra")
    expanded = LanguageGrammar(replace(world, semantic_roots=[more, *reversed(world.semantic_roots)]))
    assert len(world.semantic_roots) == 138
    for authored in world.language_root_realizations:
        assert grammar.lexeme(authored.language_key, authored.root_key).surface == authored.surface
    for language in world.languages:
        key = language.language_key
        for root in world.semantic_roots:
            lexeme = grammar.lexeme(key, root.root_key)
            assert lexeme.surface == expanded.lexeme(key, root.root_key).surface
            assert lexeme.surface == grammar.inflect(key, root.root_key).surface
        for frame in world.utterance_frames:
            bindings = {"person": "Ada"} if frame.frame_key == "epitaph_name" else {}
            text = grammar.utterance(key, frame, year=1000, bindings=bindings)
            assert text.translation("ja") != text.translation("en")
            assert text.surface and len(text.lines("ja")) == 4
            assert GlossedUtterance.from_dict(text.to_dict()) == text
    assert random.getstate() == state


def _test_world(stem="bar", ending="ma", *, syntax=None, boundary=()):
    profile = MorphologyProfile("agglutinative", (
        MorphemeDefinition("ACC", "case", ending), MorphemeDefinition("PL", "number", "i"),
        MorphemeDefinition("PST", "tense", "ta", applies_to="verb"),
        MorphemeDefinition("AGENT", "derivation", "o", applies_to="verb"),
    ), boundary_rules=boundary)
    return WorldDefinition(
        "world", "World", "Testing", languages=[
            LanguageDefinition("p", "Parent", morphology=profile, syntax=syntax or SyntaxProfile()),
            LanguageDefinition("c", "Child", parent_key="p"), LanguageDefinition("s", "Sister", parent_key="p"),
        ],
        semantic_roots=[SemanticRootDefinition(k, k, k, part_of_speech="verb" if k == "close" else "noun")
                        for k in ("gate", "guard", "close", "word")],
        language_root_realizations=[LanguageRootRealization("p", k, v)
                                    for k, v in (("gate", stem), ("guard", "ta"), ("close", "ko"))],
    )


def test_explicit_split_has_a_cursor_and_implicit_siblings_use_the_authored_parent_only():
    history = [Change(100, "p", "b", "p"), Change(100, "c", kind="split", payload={"parent_key": "p"}),
               Change(100, "p", "p", "v")]
    grammar = LanguageGrammar(_test_world(), history)
    with pytest.raises(ValueError, match="did not exist"):
        grammar.lexeme("c", "gate", year=99)
    assert grammar.lexeme("p", "gate", cursor=1).surface == "par"
    assert grammar.lexeme("c", "gate").surface == "par"
    assert grammar.lexeme("p", "gate").surface == "var"
    assert grammar.lexeme("s", "gate").surface == "bar"


@settings(max_examples=20, deadline=None)
@given(initial=st.sampled_from(("d", "b", "s", "z")), vowel=st.sampled_from(("a", "o", "u")),
       ending=st.sampled_from(("ma", "u", "a")))
def test_final_change_hits_lemma_but_not_ancestor_inflected_form(initial, vowel, ending):
    stem = initial + vowel + "r"
    grammar = LanguageGrammar(_test_world(stem, ending), [Change(10, "c", "r", "l", rule_position="final")])
    assert grammar.lexeme("c", "gate").surface == stem[:-1] + "l"
    assert grammar.inflect("c", "gate", ("ACC",)).surface == stem + ending
    assert grammar.inflect("s", "gate", ("ACC",)).surface == stem + ending


def test_morpheme_birth_after_devoicing_and_loan_after_devoicing():
    history = [Change(10, "c", "d", "t", rule_position="final"),
               Change(11, "c", kind="morphology", payload={"morpheme_key": "ACC", "form": "e"}),
               Change(12, "c", kind="lexical", payload={"root_key": "gate", "form": "eid"})]
    grammar = LanguageGrammar(_test_world("eld", "a"), history)
    assert grammar.inflect("c", "gate", ("ACC",), year=10).surface == "elda"
    assert grammar.inflect("c", "gate", ("ACC",), year=11).surface == "elte"
    assert grammar.inflect("c", "gate", ("ACC",), year=12).surface == "eide"
    assert grammar.lexeme("c", "gate").surface == "eid"
    assert grammar.inflect("s", "gate", ("ACC",)).surface == "elda"


def test_only_the_seam_can_fuse_and_deletion_keeps_the_gloss_slot():
    rule = SoundChangeRuleDefinition("join", "a+a", "e")
    grammar = LanguageGrammar(_test_world("kaara", "a", boundary=(rule,)))
    token = grammar.inflect("c", "gate", ("ACC",)).tokens[0]
    assert (token.surface, token.segments, token.glosses) == ("kaare", ("kaare", "Ø"), ("gate", "ACC"))
    assert token.underlying == ("kaara", "a")
    assert grammar.inflect("c", "close", ("AGENT", "PL")).surface == "kooi"
    assert grammar.compound("c", "guard", "gate").surface == "takaara"


@pytest.mark.parametrize("order", ORDERS)
def test_all_six_orders_and_mandatory_roles(order):
    grammar = LanguageGrammar(_test_world(syntax=SyntaxProfile(clause_order=order)))
    frame = UtteranceFrame("closed", "close", {"agent": "guard", "patient": "gate"})
    words = {"S": "ta", "O": "barma", "V": "kota"}
    assert grammar.utterance("c", frame, year=2).surface == " ".join(words[role] for role in order)


def test_analytic_and_prefix_profiles_zero_categories_and_role_agreement():
    world = _test_world()
    world.languages[0].morphology = MorphologyProfile("isolating", (
        MorphemeDefinition("ACC", "case", "ot", "particle_before"),
        MorphemeDefinition("PST", "tense", "va", "particle_after", "verb"),
    ))
    grammar = LanguageGrammar(world)
    frame = UtteranceFrame("closed", "close", {"agent": "guard", "patient": "gate"}, plural=("agent",))
    assert grammar.utterance("c", frame, year=1).surface == "ta ot bar ko va"
    with pytest.raises(ValueError):
        grammar.inflect("p", "gate", ("PST",))
    with pytest.raises(ValueError):
        grammar.inflect("p", "gate", ("ACC", "ACC"))
    world.languages[0].morphology = MorphologyProfile("agglutinative", (
        MorphemeDefinition("ACC", "case", "do", "prefix"),
    ))
    assert LanguageGrammar(world).inflect("c", "gate", ("ACC",)).surface == "dobar"


def test_world_replay_and_cli(capsys):
    assert main(["preview-utterance", "--language", VALLEY, "--grey-pass", "--year", "1100"]) == 0
    output = capsys.readouterr().out
    assert "tala-in gatu-ta gaz par-ma" in output
    assert "番人たちが古い門を閉ざした。" in output
    assert main(["preview-paradigm", "--language", VALLEY, "--grey-pass", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert {row["markers"]: row["surface"] for row in rows}["ACC"] == "parma"
    assert main(["preview-lexicon", "--language", VALLEY, "--grey-pass", "--roots", "gate,toll_gate",
                 "--format", "tsv"]) == 0
    assert "war" in capsys.readouterr().out
    assert main(["export-language", "--language", "quenic"]) == 0
    entry = json.loads(capsys.readouterr().out)["languages"][0]
    assert len(entry["dictionary"]) == 138 and len(entry["examples"]) == 8
    road = next(row for row in entry["examples"] if row["frame_key"] == "road_closed")
    assert road["ja"][-1] == "番人たちが古い道を閉ざした。"
    assert road["en"][-1] == "The guards closed the old road."
    assert main(["preview-lexicon", "--language", "absent"]) == 1
    assert "Unknown" in capsys.readouterr().err
