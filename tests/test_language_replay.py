"""Give the dictionary, saved world and name generator a single sound history."""

from dataclasses import replace
import json

import pytest

from fantasy_simulator.content.__main__ import main
from fantasy_simulator.content.grammar_cli import _trace_word
from fantasy_simulator.content.setting_bundle_schema_world import WorldDefinition
from fantasy_simulator.language.definitions import LanguageDefinition
from fantasy_simulator.language.engine import LanguageEngine
from fantasy_simulator.language.forks import create_registration
from fantasy_simulator.language.grammar import LanguageGrammar
from fantasy_simulator.language.schema import SoundChangeRuleDefinition
from fantasy_simulator.language.state import LanguageEvolutionRecord, LanguageRuntimeState
from fantasy_simulator.world import World


def _voice(year=999, **params):
    return replace(LanguageEvolutionRecord(year, "khazic", "p", "b", rule_key="voice"), **params)


@pytest.mark.parametrize("second", [
    _voice(), _voice(1000, target_token="v"), _voice(1000, rule_position="initial"),
    _voice(1000, added_name_stem="bar"),
])
def test_duplicate_occurrences_are_rejected_even_if_only_the_sound_history_is_present(second):
    world = World()
    history = [_voice(), second]
    data = world.to_dict()
    data["language_evolution_history"] = [item.to_dict() for item in history]
    with pytest.raises(ValueError, match="rule_key.*khazic.*voice"):
        World.from_dict(data)
    with pytest.raises(ValueError, match="rule_key.*khazic.*voice"):
        LanguageGrammar(world.setting_bundle.world_definition, history)
    world.language_evolution_history = history
    with pytest.raises(ValueError, match="rule_key.*khazic.*voice"):
        world.to_dict()


def test_cli_validates_keys_beyond_the_requested_prefix_and_never_prints_a_conflicting_replay(tmp_path, capsys):
    history = [_voice(), _voice(1000, source_token="b", target_token="v")]
    path = tmp_path / "history.json"
    path.write_text(json.dumps([item.to_dict() for item in history]), encoding="utf8")
    assert main(["trace-sound-changes", "--language", "khazic", "--history", str(path),
                 "--text", "papa", "--year", "999"]) == 1
    result = capsys.readouterr()
    assert not result.out and "rule_key" in result.err and "voice" in result.err


def test_engine_retries_one_record_but_rejects_repurposed_identity_before_touching_the_profile():
    engine = World().language_engine
    original = _voice(added_name_stem="bir", added_toponym_suffix="bun")
    assert engine.apply_evolution_record(original)
    profile = engine.profile("khazic")
    frozen = engine.runtime_states_snapshot()
    assert not engine.apply_evolution_record(LanguageEvolutionRecord.from_dict(original.to_dict()))
    for conflicting in (
        _voice(target_token="v"), _voice(added_name_stem="extra"),
        _voice(added_toponym_suffix="another"), _voice(rule_position="initial"),
        _voice(language_key="missing"),
    ):
        with pytest.raises(ValueError):
            engine.apply_evolution_record(conflicting)
        assert engine.profile("khazic") is profile
        assert engine.runtime_states_snapshot() == frozen
    with pytest.raises(ValueError):
        engine.runtime_state("sindral").apply_record(original)


def test_different_languages_and_different_keys_can_use_the_same_change():
    world = World()
    history = [
        _voice(), _voice(language_key="sindral"),
        _voice(1000, source_token="b", target_token="p", rule_key="revert"),
        _voice(1000, rule_key="again"),
    ]
    data = world.to_dict()
    data["language_evolution_history"] = [item.to_dict() for item in history]
    restored = World.from_dict(data)
    assert restored.language_evolution_history == history
    assert restored.language_engine.evolve_surface_form("khazic", "papa") == "baba"
    assert len(restored.language_engine.runtime_state("khazic").applied_rules) == 3


def test_generated_and_authored_keys_share_the_same_namespace():
    world = World()
    implicit = _voice(rule_key="")
    explicit = _voice(1000, rule_key="runtime:khazic:999:p>b")
    with pytest.raises(ValueError, match="rule_key"):
        LanguageGrammar(world.setting_bundle.world_definition, [implicit, explicit])


@pytest.mark.parametrize("corruption", ["duplicate", "wrong_key", "unknown"])
def test_only_the_authoritative_representation_checks_cached_identities(corruption):
    world = World()
    key = "missing" if corruption == "unknown" else "khazic"
    state = LanguageRuntimeState(key)
    if corruption == "duplicate":
        assert state.apply_record(_voice())
        state.applied_rules *= 2
    elif corruption == "wrong_key":
        state.language_key = "sindral"
    data = world.to_dict()
    data["language_runtime_states"] = {key: state.to_dict()}
    with pytest.raises(ValueError):
        World.from_dict(data)
    world._language_runtime_states[key] = state
    with pytest.raises(ValueError):
        world.to_dict()
    data["language_evolution_history"] = [_voice().to_dict()]
    restored = World.from_dict(data)
    assert restored.language_engine.evolve_surface_form("khazic", "papa") == "baba"
    assert len(restored.language_engine.runtime_state("khazic").applied_rules) == 1


def _language(*rules):
    return LanguageDefinition(
        "parent", "Parent", consonants=["r", "d", "l", "t"], vowels=["e", "i", "a", "ia"],
        seed_syllables=["read"], name_stems=["read"], toponym_suffixes=["read"], lexicon_size=1,
        sound_change_rules=list(rules), evolution_rule_pool=[SoundChangeRuleDefinition("lateral", "r", "l")],
    )


def _engine(parent, history, *others):
    setting = WorldDefinition("sound_history", "Sound History", "A sound history fixture.", languages=[parent, *others])
    engine = LanguageEngine(setting, evolution_history=history)
    for event in history:
        engine.apply_evolution_record(event)
    return engine


def _vowel_changes():
    return [
        LanguageEvolutionRecord(999, "parent", "e", "i", rule_key="raise"),
        LanguageEvolutionRecord(1000, "parent", "i", "e", rule_key="lower"),
    ]


@pytest.mark.parametrize("authored_count,expected", [(0, "riad"), (1, "riad"), (2, "read")])
def test_new_diphthong_retokenizes_between_historical_changes_only(authored_count, expected):
    changes = _vowel_changes()
    rules = [change.to_rule_definition() for change in changes]
    history = changes[authored_count:]
    engine = _engine(_language(*rules[:authored_count]), history)
    grammar = engine.grammar_at(history)
    assert _trace_word(grammar, "parent", 1000, text="read")["surface"] == expected
    assert engine.evolve_stage("parent", "read", rules) == "read"
    assert engine.evolve_surface_form("parent", "read") == expected
    assert engine.profile("parent").lexicon == [expected]
    assert [r.rule_key for r in engine.effective_sound_change_rules("parent", include_lineage=True)] == [
        "raise", "lower",
    ]


def test_names_and_the_next_innovation_use_the_same_surface_as_the_dictionary():
    history = _vowel_changes()
    engine = _engine(_language(), history)
    change = engine.derive_evolution_record("parent", year=1001, evolution_history=history)
    assert change and change.rule_key == "lateral"
    assert change.added_name_stem == change.added_toponym_suffix == "riad"


def test_branch_inherits_each_sound_until_the_split_even_in_the_same_year():
    parent = _language()
    history = [
        *_vowel_changes(),
        create_registration(parent, "child", "Child", 1000, None),
        LanguageEvolutionRecord(1000, "parent", "d", "t", rule_key="devoice"),
    ]
    engine = _engine(parent, history)
    grammar = engine.grammar_at(history)
    for key, expected in (("parent", "riat"), ("child", "riad")):
        assert _trace_word(grammar, key, 1000, text="read")["surface"] == expected
        assert engine.evolve_surface_form(key, "read") == expected
        assert engine.profile(key).lexicon == [expected]


def test_loaded_authored_split_inherits_the_parent_prefix_and_does_not_repeat_the_parent():
    history = [
        LanguageEvolutionRecord(998, "proto_aethic", "b", "p", rule_key="voiceless"),
        LanguageEvolutionRecord(999, "aethic_common", kind="split", payload={"parent_key": "proto_aethic"}),
        LanguageEvolutionRecord(1000, "proto_aethic", "p", "v", rule_key="voice"),
    ]
    data = World().to_dict()
    data["language_evolution_history"] = [r.to_dict() for r in history]
    for _ in range(2):
        restored = World.from_dict(data)
        engine = restored.language_engine
        grammar = engine.grammar_at(history)
        for key, expected in (("proto_aethic", "var"), ("aethic_common", "par")):
            assert _trace_word(grammar, key, 1000, text="bar")["surface"] == expected
            assert engine.evolve_surface_form(key, "bar") == expected
            assert engine.profile(key).lexicon[0] == expected
        data = restored.to_dict()


def test_authored_split_preserves_own_seeds_and_laws_then_can_have_its_own_daughter():
    parent = _language()
    child = LanguageDefinition(
        "child", "Child", parent_key="parent", lexicon_size=2, seed_syllables=["red"],
        sound_change_rules=[SoundChangeRuleDefinition("devoice", "d", "t")],
    )
    sister = LanguageDefinition("sister", "Sister", parent_key="parent", lexicon_size=1)
    history = [
        *_vowel_changes(),
        LanguageEvolutionRecord(1000, "child", kind="split", payload={"parent_key": "parent"}),
        LanguageEvolutionRecord(1000, "parent", "r", "d", rule_key="after"),
        LanguageEvolutionRecord(1000, "child", "r", "l", rule_key="lateral"),
        create_registration(child, "daughter", "Daughter", 1000, None),
        LanguageEvolutionRecord(1000, "child", "l", "r", rule_key="back"),
    ]
    engine = _engine(parent, history, child, sister)
    grammar = engine.grammar_at(history)
    forms = {"parent": ["diad"], "child": ["riat", "ret"], "sister": ["read"], "daughter": ["liat", "let"]}
    for key, expected in forms.items():
        assert _trace_word(grammar, key, 1000, text="read")["surface"] == expected[0]
        assert engine.evolve_surface_form(key, "read") == expected[0]
        assert engine.profile(key).lexicon == expected
    rules = engine.effective_sound_change_rules("daughter", include_lineage=True)
    assert [r.rule_key for r in rules] == ["raise", "lower", "devoice", "lateral"]


@pytest.mark.parametrize("register", [False, True])
def test_parent_must_exist_at_an_authored_or_registered_daughter_split(register):
    parent = _language()
    child = LanguageDefinition("child", "Child", parent_key="parent")
    descendant = LanguageDefinition("later", "Later", parent_key="child")
    history = [
        create_registration(child, "later", "Later", 999, None) if register else
        LanguageEvolutionRecord(999, "later", kind="split", payload={"parent_key": "child"}),
        LanguageEvolutionRecord(1000, "child", kind="split", payload={"parent_key": "parent"}),
    ]
    languages = [child] if register else [child, descendant]
    with pytest.raises(ValueError, match="Parent language.*later"):
        _engine(parent, history, *languages)


def test_engine_can_replay_a_complete_history_without_a_runtime_cache():
    world = World()
    history = [_voice(added_name_stem="bir", added_toponym_suffix="bel")]
    definition = world.setting_bundle.world_definition
    engine = LanguageEngine(definition, evolution_history=history)
    assert engine.evolve_surface_form("khazic", "papa") == "baba"
    assert engine.runtime_state("khazic").derived_name_stems == ["bir"]
    assert engine.runtime_state("khazic").derived_toponym_suffixes == ["bel"]
    assert not engine.apply_evolution_record(history[0])
    with pytest.raises(ValueError, match="Unknown language"):
        LanguageEngine(definition, evolution_history=[_voice(language_key="missing")])


def test_replaying_a_whole_save_only_copies_the_final_runtime_state(monkeypatch):
    data = World().to_dict()
    changes = [
        LanguageEvolutionRecord(900 + i, "khazic", *pair, rule_key=f"record_{i}")
        for i, pair in enumerate([("p", "b"), ("b", "p")] * 12)
    ]
    data["language_evolution_history"] = [c.to_dict() for c in changes]
    data["language_runtime_states"] = {"sindral": LanguageRuntimeState("sindral").to_dict()}
    copied = []
    snapshot = LanguageEngine.runtime_states_snapshot

    def count_copies(engine):
        states = snapshot(engine)
        copied.append(sum(len(state.applied_rules) for state in states.values()))
        return states

    monkeypatch.setattr(LanguageEngine, "runtime_states_snapshot", count_copies)
    restored = World.from_dict(data)
    states = restored._language_runtime_states
    assert states["sindral"] == LanguageRuntimeState("sindral")
    assert states["khazic"].applied_rules == [change.to_rule_definition() for change in changes]
    assert sum(copied) <= len(changes)
    assert restored.language_engine.apply_evolution_record(_voice())
    assert len(states["khazic"].applied_rules) == len(changes)


@pytest.mark.parametrize("api", ["names", "dictionary", "with_engine"])
@pytest.mark.parametrize("problem", ["chronological", "Unknown language"])
def test_reconstruction_requires_complete_ordered_prefixes(api, problem):
    definition = World().setting_bundle.world_definition
    history = [_voice(1000), _voice(999, rule_key="stop", source_token="b", target_token="v")]
    if problem == "Unknown language":
        history = [_voice(language_key="missing")]
    with pytest.raises(ValueError, match=problem):
        if api == "names":
            LanguageEngine(definition, evolution_history=history)
        else:
            engine = LanguageEngine(definition) if api == "with_engine" else None
            LanguageGrammar(definition, history, engine=engine)


def test_legacy_shifts_with_different_execution_order_are_a_different_definition():
    world = World()
    bundle = world.setting_bundle
    khazic = next(lang for lang in bundle.world_definition.languages if lang.language_key == "khazic")
    khazic.sound_shifts = {"p": "b", "b": "v"}
    world.setting_bundle = bundle
    change = LanguageEvolutionRecord(world.year, "khazic", "v", "f")
    world._apply_language_evolution_record(change)
    world.language_evolution_history.append(change)
    assert world.language_engine.evolve_surface_form("khazic", "papa") == "fafa"
    khazic.sound_shifts = {"b": "v", "p": "b"}
    world.setting_bundle = bundle
    assert world.language_engine.evolve_surface_form("khazic", "papa") == "baba"
    assert not world.language_evolution_history
    assert not world._language_runtime_states.get("khazic", LanguageRuntimeState("khazic")).applied_rules
