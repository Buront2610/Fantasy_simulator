from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from fantasy_simulator.content.setting_bundle import (
    LanguageDefinition,
    LanguageRootRealization,
    SemanticRootDefinition,
    SettingBundle,
    WorldDefinition,
)
from fantasy_simulator.language.grammar import LanguageGrammar
from fantasy_simulator.language.grammar_schema import (
    MorphemeDefinition, MorphologyProfile, SyntaxProfile, UtteranceFrame,
)
from fantasy_simulator.language.schema import SoundChangeRuleDefinition
from fantasy_simulator.language.state import LanguageEvolutionRecord, LanguageRuntimeState
from fantasy_simulator.persistence.migrations import CURRENT_VERSION
from fantasy_simulator.persistence.save_load import load_simulation, load_simulation_with_reason, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World
from fantasy_simulator.world_language.branches import register_daughter_language
from fantasy_simulator.world_language.inscriptions import grammar_for


def _world() -> World:
    world = World(year=100)
    initial = MorphologyProfile("agglutinative", (
        MorphemeDefinition("ACC", "case", "ma", "suffix", "noun"),
        MorphemeDefinition("PL", "number", "an", "suffix", "noun"),
    ))
    world.setting_bundle = SettingBundle(1, WorldDefinition(
        "branches", "Branches", "A branching example",
        languages=[
            LanguageDefinition("parent", "Parent", seed_syllables=["bar", "tar", "ko"],
                               evolution_interval_years=2, morphology=initial, syntax=SyntaxProfile(),
                               evolution_rule_pool=[
                                   SoundChangeRuleDefinition("labial", "b", "p"),
                                   SoundChangeRuleDefinition("dental", "t", "d"),
                                   SoundChangeRuleDefinition("vowel", "a", "e"),
                               ]),
            LanguageDefinition("sibling", "Static Sibling", parent_key="parent"),
        ],
        semantic_roots=[
            SemanticRootDefinition("gate", "gate", "gate"),
            SemanticRootDefinition("guard", "guard", "guard"),
            SemanticRootDefinition("seal", "seal", "seal", part_of_speech="verb"),
        ],
        language_root_realizations=[
            LanguageRootRealization("parent", "gate", "bar"),
            LanguageRootRealization("parent", "guard", "tar"),
            LanguageRootRealization("parent", "seal", "ko"),
        ],
        utterance_frames=[
            UtteranceFrame("seal_gate", "seal", {"agent": "guard", "patient": "gate"}, plural=("agent",)),
        ],
    ))
    return world


def _record(world: World, kind: str, key: str = "parent", /, **fields: str) -> None:
    # Typed grammar changes are authored here; the production simulation currently
    # creates sound records automatically, and the branch API uses this same ledger.
    if kind == "sound":
        record = LanguageEvolutionRecord(world.year, key, **fields)
        assert world._apply_language_evolution_record(record)
    else:
        record = LanguageEvolutionRecord(world.year, key, kind=kind, payload=fields)
    world.language_evolution_history.append(record)


def _register(world: World, key: str = "daughter", parent: str = "parent", **kwargs: int | None):
    return register_daughter_language(world, parent_key=parent, language_key=key,
                                      display_name=key.capitalize(), **kwargs)


def _start_branch(world: World) -> None:
    _record(world, "lexical", root_key="guard", form="dar")
    _record(world, "morphology", morpheme_key="PL", form="in")
    _record(world, "syntax", parameter="clause_order", value="VSO")
    _record(world, "sound", source_token="r", target_token="l", rule_position="final",
            added_name_stem="tal", added_toponym_suffix="ir")
    _register(world)


def test_fold_at_registration_same_year_interleaves_sound_lexicon_morphology_and_syntax():
    world = _world()
    _start_branch(world)
    split_cursor = len(world.language_evolution_history)
    parent_naming_lexicon = world.language_engine.profile("parent").lexicon
    _record(world, "sound", source_token="b", target_token="m", added_name_stem="kiv", added_toponym_suffix="un")
    _record(world, "syntax", parameter="clause_order", value="OVS")
    _record(world, "morphology", morpheme_key="PL", form="ul")
    _record(world, "lexical", root_key="guard", form="san")
    grammar = grammar_for(world)

    with pytest.raises(ValueError, match="did not exist"):
        grammar.lexeme("daughter", "gate", year=world.year - 1)
    with pytest.raises(ValueError, match="did not exist"):
        grammar.lexeme("daughter", "gate", year=world.year, cursor=split_cursor - 1)
    assert grammar.lexeme("parent", "gate", cursor=split_cursor - 1).surface == "bal"
    assert grammar.lexeme("parent", "gate").surface == "mal"
    assert grammar.lexeme("daughter", "gate", year=world.year, cursor=split_cursor).surface == "bal"
    assert grammar.inflect("daughter", "gate", ("ACC",)).surface == "barma"
    assert grammar.utterance("daughter", "seal_gate", year=world.year).surface == "ko darin barma"
    assert grammar.utterance("parent", "seal_gate", year=world.year).surface != "ko darin barma"
    assert grammar.lexeme("sibling", "gate").surface == "bar"
    assert world.language_engine.profile("daughter").lexicon == parent_naming_lexicon
    definition = next(item for item in world.language_engine.language_definitions if item.language_key == "daughter")
    assert definition.name_stems == ["tal"]
    assert world.language_engine.evolve_surface_form("daughter", "bar") == "bal"
    assert [rule.source for rule in world.language_engine.effective_sound_change_rules(
        "daughter", include_lineage=True,
    )] == ["r"]


def test_nested_branch_freezes_each_ancestors_own_split_and_keeps_historical_snapshots_separate():
    world = _world()
    _start_branch(world)
    world.advance_time(1)
    _record(world, "sound", "daughter", source_token="b", target_token="p")
    _register(world, "granddaughter", "daughter")
    _record(world, "sound", "daughter", source_token="p", target_token="f")
    _record(world, "sound", "parent", source_token="b", target_token="m")
    grammar = grammar_for(world)
    assert [grammar.lexeme(key, "gate").surface for key in
            ("parent", "daughter", "granddaughter")] == ["mal", "fal", "pal"]
    assert grammar.inflect("granddaughter", "gate", ("ACC",)).surface == "parma"
    assert world.language_engine.evolve_surface_form("granddaughter", "bar") == "pal"
    assert world.describe_language_lineage("granddaughter") == ["Parent", "Daughter", "Granddaughter"]
    assert world.language_engine.resolve_language() is None  # A split adds no new residents or site assignment.
    assert world.setting_bundle.world_definition.languages[-1].language_key == "sibling"

    # Grammatical snapshots neither import later births from the running engine
    # nor mutate the live roster when created from a different history prefix.
    past = world.language_engine.grammar_at(world.language_evolution_history[:5])
    assert "granddaughter" not in past.lexicon.languages
    with pytest.raises(ValueError, match="Unknown language"):
        past.lexeme("granddaughter", "gate")
    assert LanguageGrammar(world.setting_bundle.world_definition, world.language_evolution_history).lexeme(
        "granddaughter", "gate",
    ) == grammar.lexeme("granddaughter", "gate")


def test_active_world_roundtrip_replays_branch_history_instead_of_serialized_name_cache(tmp_path: Path):
    world = _world()
    _start_branch(world)
    world.advance_time(1)
    _record(world, "sound", "daughter", source_token="b", target_token="p")
    _register(world, "granddaughter", "daughter")
    _record(world, "sound", "parent", source_token="b", target_token="m")
    simulator = Simulator(world, events_per_year=0, seed=17)
    path = tmp_path / "language.json"
    assert save_simulation(simulator, str(path))
    canonical = json.loads(path.read_text(encoding="utf-8"))
    assert canonical["schema_version"] == CURRENT_VERSION == 9
    state = canonical["world"]
    assert "daughter" not in {row["language_key"]
                              for row in state["setting_bundle"]["world_definition"]["languages"]}
    assert state["language_evolution_history"][4]["payload"]["parent_key"] == "parent"

    for cache in ({}, {"daughter": LanguageRuntimeState(
        "daughter", [SoundChangeRuleDefinition("incorrect_cache", "p", "f")], ["wrong"], ["wrong"],
    ).to_dict()}):
        state["language_runtime_states"] = cache
        path.write_text(json.dumps(canonical), encoding="utf-8")
        loaded = load_simulation(str(path))
        assert loaded is not None
        other = loaded.world
        assert other.language_status() == world.language_status()
        assert grammar_for(other).utterance("granddaughter", "seal_gate", year=101) == (
            grammar_for(world).utterance("granddaughter", "seal_gate", year=101)
        )
        assert "incorrect_cache" not in {rule.rule_key for rule in other.language_engine.effective_sound_change_rules(
            "daughter", include_lineage=True,
        )}
        control = World.from_dict(world.to_dict())
        control.advance_time(6)
        other.advance_time(6)
        assert other.language_evolution_history == control.language_evolution_history
        assert other.language_status() == control.language_status()


def test_yearly_simulation_uses_split_relative_interval_and_leaves_other_trajectories_unchanged():
    worlds = [_world() for _ in range(3)]
    for world in worlds:
        world.advance_time(1)
    _register(worlds[1])
    _register(worlds[2])
    _register(worlds[2], "distant", evolution_interval_years=1)
    for world in worlds:
        world.advance_time(6)
    baseline = worlds[0].language_evolution_history
    for world in worlds[1:]:
        assert [r for r in world.language_evolution_history if r.language_key == "parent"] == baseline
        daughters = world.language_evolution_records("daughter")
        assert daughters[0].kind == "split" and daughters[0].year == 101
        assert daughters[1].kind == "sound" and daughters[1].year == 103
    assert worlds[1].language_evolution_records("daughter") == worlds[2].language_evolution_records("daughter")


def test_default_eight_languages_keep_their_forms_events_and_endonyms_after_opt_in_branch():
    normal, branched = World(), World()
    original = normal.setting_bundle.world_definition.languages
    keys = {row.language_key for row in original}
    assert len(keys) == 8
    branched.advance_time(2)
    _register(branched, parent="quenic", evolution_interval_years=3)
    normal.advance_time(22)
    branched.advance_time(20)
    assert branched.language_status()[:8] == normal.language_status()
    old_language_history = [r for r in branched.language_evolution_history if r.language_key in keys]
    assert old_language_history == normal.language_evolution_history
    assert branched.location_name_history == normal.location_name_history
    assert {loc.id: loc.generated_endonym for loc in branched.grid.values()} == {
        loc.id: loc.generated_endonym for loc in normal.grid.values()
    }
    left, right = grammar_for(normal), grammar_for(branched)
    for key in sorted(keys):
        assert [left.lexeme(key, root).surface for root in left.lexicon.roots] == [
            right.lexeme(key, root).surface for root in left.lexicon.roots
        ]


@pytest.mark.parametrize("key,parent,display,interval", [
    ("parent", "parent", "Duplicate", 1), ("missing_child", "missing", "Missing parent", 2),
    ("bad key", "parent", "Bad identifier", 1), ("bad_name", "parent", "Bad\nname", 1),
    ("bad_interval", "parent", "Bad interval", -1), ("bool_interval", "parent", "Bad interval", True),
])
def test_registration_validation_is_atomic(key, parent, display, interval):
    world = _world()
    payload, engine = world.to_dict(), world.language_engine
    with pytest.raises(ValueError):
        register_daughter_language(world, parent_key=parent, language_key=key, display_name=display,
                                   evolution_interval_years=interval)
    assert world.to_dict() == payload
    assert world.language_engine is engine


@pytest.mark.parametrize("corruption", ["future", "unknown_parent", "duplicate", "predates"])
def test_loaded_runtime_branch_validates_durable_history(corruption, tmp_path: Path):
    world = _world()
    _register(world)
    simulator = Simulator(world, seed=17)
    path = tmp_path / "broken.json"
    assert save_simulation(simulator, str(path))
    payload = json.loads(path.read_text(encoding="utf-8"))
    history = payload["world"]["language_evolution_history"]
    if corruption == "future":
        history[0]["year"] += 1
    elif corruption == "unknown_parent":
        history[0]["payload"]["parent_key"] = "absent"
    elif corruption == "duplicate":
        history.append(history[0])
    else:
        history.insert(0, LanguageEvolutionRecord(world.year, "daughter", "b", "p").to_dict())
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_simulation_with_reason(str(path)) == (None, "corrupted")


def test_story_metadata_can_change_without_rebasing_a_daughters_founding_inputs():
    world = _world()
    _start_branch(world)
    _record(world, "sound", "daughter", source_token="b", target_token="p")
    before = world.language_status()
    bundle = world.setting_bundle
    bundle.world_definition.lore_text = "Updated lore."
    world.setting_bundle = bundle
    assert world.language_status() == before
    assert grammar_for(world).lexeme("daughter", "gate").surface == "pal"

    changed = world.setting_bundle
    authored_roots = changed.world_definition.language_root_realizations
    authored_roots[0] = replace(authored_roots[0], surface="ka")
    with pytest.raises(ValueError, match="founding language definitions"):
        world.setting_bundle = changed
    assert grammar_for(world).lexeme("daughter", "gate").surface == "pal"


def test_cache_only_legacy_state_is_read_without_inventing_a_history():
    world = _world()
    payload = world.to_dict()
    payload["language_runtime_states"]["parent"] = LanguageRuntimeState(
        "parent", [SoundChangeRuleDefinition("legacy", "b", "p")], ["pal"], [],
    ).to_dict()
    old = World.from_dict(payload)
    assert old.language_evolution_history == []
    assert old.language_engine.evolve_surface_form("parent", "bar") == "par"
    before = old.to_dict()
    with pytest.raises(ValueError, match="legacy runtime cache"):
        _register(old)
    assert old.to_dict() == before


def test_borrowing_cannot_target_a_child_before_registration():
    world = _world()
    _start_branch(world)
    grammar = grammar_for(world)
    with pytest.raises(ValueError, match="did not exist"):
        grammar.borrowing("daughter", "gate", source_language="parent", source_root="gate", year=99)
    loan = grammar.borrowing("daughter", "gate", source_language="parent", source_root="gate", year=100)
    assert loan.payload["source_form"] == "bal"


def _author_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "fantasy_simulator.content", *args],
                          capture_output=True, encoding="utf-8", timeout=15)


def test_authoring_cli_branches_only_a_new_save_and_reads_attested_forms(tmp_path: Path):
    original, branch = (tmp_path / name for name in ("original.json", "branch.json"))
    world = _world()
    _record(world, "sound", source_token="r", target_token="l", rule_position="final")
    assert save_simulation(Simulator(world, seed=17), str(original))
    unchanged = original.read_bytes()

    args = ["--parent", "parent", "--language", "daughter", "--name", "娘のことば", "--interval", "1"]
    result = _author_cli("split-language", str(original), str(branch), *args)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["payload"]["display_name"] == "娘のことば"
    assert original.read_bytes() == unchanged
    assert branch.is_file()

    view = _author_cli("inspect-language", str(branch), "--language", "daughter",
                       "--year", "100", "--root", "gate", "--marker", "ACC")
    assert view.returncode == 0, view.stderr
    data = json.loads(view.stdout)
    assert data["lineage"] == ["parent", "daughter"]
    assert data["word"]["surface"] == "barma"
    assert data["stage_id"].startswith("g1:2:")
    earlier = _author_cli("inspect-language", str(branch), "--language", "daughter", "--year", "99")
    assert earlier.returncode == 1 and "did not exist" in earlier.stderr
    future = _author_cli("inspect-language", str(branch), "--language", "daughter", "--year", "101")
    assert future.returncode == 1 and "after the saved year" in future.stderr

    saved = branch.read_bytes()
    assert _author_cli("split-language", str(original), str(original), *args).returncode == 1
    assert _author_cli("split-language", str(original), str(branch), *args).returncode == 1
    assert original.read_bytes() == unchanged and branch.read_bytes() == saved
