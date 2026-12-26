"""Give the dictionary, saved world and name generator a single sound history."""

from dataclasses import replace
import json

import pytest

from fantasy_simulator.content.__main__ import main
from fantasy_simulator.language.grammar import LanguageGrammar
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
