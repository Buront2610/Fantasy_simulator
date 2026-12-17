"""Historical phonology, inheritance, and bounded evaluation contracts."""

from __future__ import annotations

from unittest.mock import patch

from hypothesis import given, settings, strategies as st
import pytest

from fantasy_simulator.content.setting_bundle import LanguageDefinition, WorldDefinition
from fantasy_simulator.language.engine import LanguageEngine
from fantasy_simulator.language.evolution import MAX_EVOLUTION_SAMPLES
from fantasy_simulator.language.laws import cause_group
from fantasy_simulator.language.phonology import default_feature_sets
from fantasy_simulator.language.schema import SoundChangeRuleDefinition as Rule
from fantasy_simulator.language.state import LanguageEvolutionRecord
from fantasy_simulator.language.surface import SurfaceFormEvolver
from fantasy_simulator.world import World


def _engine(*languages: LanguageDefinition) -> LanguageEngine:
    return LanguageEngine(WorldDefinition(
        world_key="history", display_name="History", lore_text="", languages=list(languages),
    ))


def test_rules_are_not_phonemes_and_stages_have_their_own_inventory() -> None:
    engine = World().language_engine
    rules = engine.effective_sound_change_rules("quenic")
    assert engine.evolve_stage("quenic", "andor", rules) == "anor"
    assert engine.evolve_surface_form("proto_quenic", "dor") == "ndor"
    assert engine.evolve_surface_form("quenic", "dor") == "nor"
    assert engine.evolve_surface_form("sindral", "dor") == "ndar"

    engine = _engine(
        LanguageDefinition("proto", "Proto", consonants=["s", "h"], sound_shifts={"s": "t"}),
        LanguageDefinition("child", "Child", parent_key="proto", consonants=["sh", "t"]),
    )
    first = Rule("s-to-t", "s", "t")
    unrelated = Rule("initial-sh", "sh", "f", position="initial")
    assert engine.evolve_stage("proto", "asha", (first, unrelated)) == "atha"
    assert engine.evolve_stage("child", "asha", (first, unrelated)) == "asha"
    assert engine.evolve_surface_form("child", "asha") == "atha"


def test_feature_cache_matches_whole_phones_and_respects_authored_replacements() -> None:
    extras = ("dor", "ndor", "qu", "tor", "ter", "win", "wyn")
    features = default_feature_sets(vowels=["a", "i"], consonants=["th", "gh", "d"], additional_segments=extras)
    assert features["vowel"] == {"a", "i"}
    assert features["fricative"] == {"th", "gh"}
    assert features["stop"] == {"d"}
    assert features is default_feature_sets(
        vowels=["i", "a"], consonants=["d", "gh", "th"], additional_segments=reversed(extras),
    )
    elder = World().setting_bundle.world_definition.languages[0]
    assert elder.language_key == "elder_speech"
    engine = _engine(elder)
    sets = engine._feature_sets(elder, vowels=elder.vowels, consonants=elder.consonants)
    assert sets["stop"] == {"d"}
    assert sets["fricative"] == {"s", "th", "v"}

    custom = _engine(
        LanguageDefinition("narrow", "Narrow", consonants=["t", "d"], stop_consonants=["d"]),
        LanguageDefinition("wide", "Wide", consonants=["t", "d"]),
        LanguageDefinition("child", "Child", parent_key="narrow"),
    )
    rule = Rule("after-stop", "a", "o", before="stop")
    assert custom.evolve_stage("narrow", "tada", (rule,)) == "tado"
    assert custom.evolve_stage("child", "tada", (rule,)) == "tado"
    assert custom.evolve_stage("wide", "tada", (rule,)) == "todo"


def test_earlier_rule_cannot_see_a_later_rules_output_or_its_own_output() -> None:
    engine = World().language_engine
    assert engine.evolve_stage("khazic", "pa", (Rule("old", "k", "t"), Rule("new", "p", "k"))) == "ka"
    assert engine.evolve_stage("khazic", "aa", (Rule("double", "a", "aa"),)) == "aaaa"
    assert engine.evolve_stage("khazic", "thor", (
        Rule("old-frication", "d", "dh"), Rule("later-voicing", "th", "d"),
        Rule("vowel", "o", "ou"), Rule("liquid", "r", "l"),
    )) == "doul"
    assert engine.evolve_stage("khazic", "aaa bbb", ()) == "aaa bbb"


def test_segment_ownership_handles_cross_boundary_fusion_deletion_and_zero() -> None:
    engine = World().language_engine
    segments = ("at", "h", "", "ar")
    assert engine.evolve_segments("khazic", segments, (Rule("noop", "i", "u"),)) == segments
    assert engine.evolve_segments("khazic", segments, (Rule("fuse", "th", "zz"),)) == ("azz", "", "", "ar")
    assert engine.evolve_segments("khazic", ("ana", "za"), (Rule("drop", "az", ""),)) == ("an", "a")
    assert engine.evolve_segments("khazic", ("ka", "t"), (Rule("drop", "kat", ""),)) == ("", "")
    assert engine.evolve_segments("khazic", (), (Rule("x", "a", "aaa"),)) == ()
    final = Rule("devoice", "d", "t", position="final")
    assert engine.evolve_segments("aethic_common", ("eld", ""), (final,)) == ("elt", "")
    assert engine.evolve_segments("aethic_common", ("eld", "e"), (final,)) == ("eld", "e")


@given(
    st.lists(st.text(alphabet="athgkdro", max_size=6), max_size=5),
    st.lists(st.tuples(
        st.text(alphabet="athgkdro", min_size=1, max_size=3),
        st.text(alphabet="athgkdro", max_size=3),
        st.sampled_from(["any", "initial", "medial", "final"]),
    ), max_size=4),
)
@settings(max_examples=100, deadline=None)
def test_segmented_output_preserves_whole_word_and_gloss_slot_count(segments, specs) -> None:
    engine = _engine(LanguageDefinition("lang", "Lang"))
    rules = tuple(Rule(str(i), source, target, position=pos) for i, (source, target, pos) in enumerate(specs))
    changed = engine.evolve_segments("lang", segments, rules)
    assert len(changed) == len(segments)
    assert "".join(changed) == engine.evolve_stage("lang", "".join(segments), rules)


def test_parent_runtime_innovations_do_not_leak_through_lexicon_rules_or_maps() -> None:
    engine = World().language_engine
    children = ("quenic", "sindral")
    before = {key: list(engine.profile(key).lexicon) for key in children}
    other = engine.profile("khazic")
    assert "gal" in engine.profile("proto_quenic").lexicon
    record = LanguageEvolutionRecord(1017, "proto_quenic", "l", "r", rule_key="new-parent")
    assert engine.apply_evolution_record(record)
    assert not engine.apply_evolution_record(record)
    assert engine.profile("khazic") is other
    assert not engine._profile_cache.keys() & set(children)
    assert "gar" in engine.profile("proto_quenic").lexicon
    cold = LanguageEngine(engine.world_definition, runtime_states=engine.runtime_states_snapshot())
    for descendant in children:
        for instance in (engine, cold):
            assert instance.profile(descendant).lexicon == before[descendant]
            assert instance.evolve_surface_form(descendant, "gal") == "gal"
            assert "l" not in instance.effective_sound_shift_map(descendant)
            rules = instance.effective_sound_change_rules(descendant, include_lineage=True)
            assert all(rule.rule_key != "new-parent" for rule in rules)


def test_inheritance_does_not_repeat_static_ancestor_changes() -> None:
    engine = _engine(
        LanguageDefinition("root", "Root", seed_syllables=["ka"], sound_shifts={"k": "kk"}),
        LanguageDefinition("child", "Child", parent_key="root"),
        LanguageDefinition("leaf", "Leaf", parent_key="child"),
    )
    for key in ("root", "child", "leaf"):
        assert engine.profile(key).lexicon[0] == "kka"


def test_child_seeds_keep_slots_even_when_the_parent_pool_is_full() -> None:
    engine = World().language_engine
    assert engine.profile("quenic").lexicon[-3:] == ["lume", "nare", "sere"]
    assert engine.profile("sindral").lexicon[-3:] == ["bran", "thel", "gwyn"]
    assert engine.profile("aethic_common").lexicon[-3:] == ["ash", "bryn", "vale"]
    custom = _engine(
        LanguageDefinition("root", "Root", seed_syllables=["aa", "bb", "cc", "dd"], lexicon_size=4),
        LanguageDefinition("child", "Child", parent_key="root", seed_syllables=["dd", "ee", "ee"], lexicon_size=3),
    )
    assert custom.profile("child").lexicon == ["aa", "dd", "ee"]


def test_lazy_forms_separate_rules_with_identical_counts_and_memoize_empty_output() -> None:
    engine = World().language_engine
    drops = (Rule("alternate", "kat", ""),)
    shift = (Rule("alternate", "kat", "gat"),)
    from fantasy_simulator.language import surface
    with patch.object(surface, "apply_sound_change_rules", wraps=surface.apply_sound_change_rules) as apply:
        assert engine.evolve_stage("khazic", "kat", drops) == ""
        assert engine.evolve_stage("khazic", "kat", drops) == ""
        assert engine.evolve_stage("khazic", "kat", shift) == "gat"
        assert apply.call_count == 2
        engine.invalidate_caches()
        assert engine.evolve_stage("khazic", "kat", drops) == ""
        assert apply.call_count == 3


def test_candidate_checks_are_bounded_and_do_not_materialize_profiles() -> None:
    engine = _engine(LanguageDefinition("custom", "Custom", lexicon_size=150, seed_syllables=["ipa"]))
    assert not engine._profile_cache
    engine.derive_evolution_record("custom", year=1017, evolution_history=[])
    assert not engine._profile_cache
    rule = Rule("initial", "p", "t", position="initial")
    sample = ["ipa"] * MAX_EVOLUTION_SAMPLES + ["pa"]
    planner = engine._evolution_planner
    assert not planner._rule_changes_any_form("custom", rule, sample)
    assert planner._rule_changes_any_form("custom", rule, list(reversed(sample)))
    assert all(isinstance(stage, SurfaceFormEvolver) for stage in engine._stage_cache["custom"].values())


@pytest.mark.parametrize("cause,group", [
    ("location_control_changed", "contact"),
    ("route_reopened", "contact"),
    ("natural_environment_shift", "isolation"),
])
def test_missing_world_events_are_classified(cause: str, group: str) -> None:
    assert cause_group(cause) == group


def test_generic_drift_never_introduces_an_unlisted_digraph_or_repeats_a_law() -> None:
    engine = _engine(LanguageDefinition(
        "custom", "Custom", consonants=["t", "r"], vowels=["e", "i", "a"], seed_syllables=["te", "ri"],
    ))
    history = []
    for year in range(1000, 1100):
        record = engine.derive_evolution_record(
            "custom", year=year, evolution_history=history, cause_key="route_blocked",
        )
        if record:
            assert engine.apply_evolution_record(record)
            history.append(record)
    assert any(record.rule_key.startswith("law:") for record in history)
    assert any(record.rule_key.startswith("fallback:") for record in history)
    assert all(r.target_token in {"t", "r", "e", "i", "a"} for r in history if r.rule_key.startswith("fallback:"))
    assert len({(r.source_token, r.target_token, r.rule_position) for r in history}) == len(history)
    assert "tss" not in engine.evolve_surface_form("custom", "te")
