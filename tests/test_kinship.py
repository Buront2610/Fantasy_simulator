"""Parentage evidence, traceability, graph safety, and real save/CLI entry points."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from string import Formatter

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fantasy_simulator.character import Character
from fantasy_simulator.character_model.family_tree import build_family_tree
from fantasy_simulator.character_model.kinship import build_kinship_index
from fantasy_simulator.character_model.kinship_evidence import ParentageSource, _cyclic_links
from fantasy_simulator.events.family import resolve_birth_event
from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.kinship_presenter import comparison_lines, lineage_lines
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord


def _world(*people: str) -> World:
    world = World()
    for char_id in people:
        world.add_character(Character(char_id.capitalize(), 25, "female", "Human", "Warrior", char_id=char_id))
    return world


def _parents(world: World, child: str, *parent_ids: str) -> None:
    person = world.get_character_by_id(child)
    assert person is not None
    for parent in parent_ids:
        person.add_relation_tag(parent, "parent")


def _birth(world: World, key: str, child: str, *parents: str, params=None) -> None:
    world.record_event(WorldEventRecord(
        record_id=key,
        kind="birth",
        year=world.year,
        primary_actor_id=child,
        secondary_actor_ids=list(parents),
        render_params={"child_id": child, "parent_ids": list(parents)} if params is None else params,
    ))


@pytest.fixture(autouse=True)
def _reset_locale():
    previous = get_locale()
    set_locale("en")
    yield
    set_locale(previous)


def test_producer_birth_round_trip_is_deduplicated_and_keeps_provenance(tmp_path) -> None:
    world = _world("ari", "bea")
    ari, bea = world.characters
    sim = Simulator(world, seed=17)
    result = resolve_birth_event(ari, bea, world, rng=sim.rng)
    sim._record_event(result)
    child_id = result.affected_characters[0]
    event_id = world.event_records[0].record_id
    bea.alive = False
    target = tmp_path / "birth.json"
    assert save_simulation(sim, str(target))
    loaded = load_simulation(str(target))
    assert loaded is not None
    graph = build_kinship_index(loaded.world)

    assert graph.parents[child_id] == ("ari", "bea")
    assert graph.children["bea"] == (child_id,)
    assert graph.ancestors(child_id).paths_to("bea") == ((child_id, "bea"),)
    assert graph.evidence[child_id, "ari"] == (
        ParentageSource("birth", event_id),
        ParentageSource("child_tag", "ari", (event_id,)),
        ParentageSource("parent_tag", child_id, (event_id,)),
    )
    assert not graph.members["bea"].alive
    assert not graph.issues


def test_diamond_and_separate_branches_preserve_equal_witnesses_and_all_shared_ancestors() -> None:
    world = _world("a", "b", "left", "right", "old", "extra")
    _parents(world, "a", "right", "left")
    _parents(world, "b", "extra", "right")
    _parents(world, "left", "old", "extra")
    _parents(world, "right", "old")
    graph = build_kinship_index(world)
    a = graph.ancestors("a")

    assert dict(a.generations) == {"left": 1, "right": 1, "extra": 2, "old": 2}
    assert a.shortest_path_counts["old"] == 2
    assert a.paths_to("old") == (("a", "left", "old"), ("a", "right", "old"))
    assert a.paths_to("old", limit=1) == (("a", "left", "old"),)
    assert graph.descendants("old").paths_to("a") == (("old", "left", "a"), ("old", "right", "a"))
    compare = graph.compare("a", "b")
    assert [(item.ancestor_id, item.first_generations, item.second_generations)
            for item in compare.shared_ancestors] == [("right", 1, 1), ("extra", 2, 1), ("old", 2, 2)]
    assert graph.compare("a", "old").lineal_relation == "ancestor"
    assert graph.compare("old", "a").lineal_relation == "descendant"
    with pytest.raises(ValueError):
        graph.compare("a", "a")
    with pytest.raises(KeyError):
        graph.ancestors("absent")


def test_one_sided_parent_and_child_tags_do_not_turn_social_ties_into_blood() -> None:
    world = _world("sibling_1", "sibling_2", "known_parent", "peer", "same_name")
    first, second, known, peer, same_name = world.characters
    known.add_relation_tag(first.char_id, "child")
    second.add_relation_tag(known.char_id, "parent")
    known.add_relation_tag(peer.char_id, "co_parent")
    peer.add_relation_tag(second.char_id, "family")
    peer.add_relation_tag(first.char_id, "spouse")
    first.spouse_id = peer.char_id
    first.add_relation_tag(same_name.char_id, "mentor")
    first.update_relationship(same_name.char_id, 100)
    same_name.name = known.name
    world.record_event(WorldEventRecord(
        record_id="social", kind="marriage", primary_actor_id=first.char_id, secondary_actor_ids=[peer.char_id],
    ))
    graph = build_kinship_index(world)

    assert graph.parents == {"sibling_1": ("known_parent",), "sibling_2": ("known_parent",)}
    assert graph.evidence[first.char_id, known.char_id] == (ParentageSource("child_tag", known.char_id),)
    shared = graph.compare(first.char_id, second.char_id).shared_ancestors
    assert [item.ancestor_id for item in shared] == ["known_parent"]
    assert not graph.compare(first.char_id, peer.char_id).shared_ancestors
    assert not graph.compare(first.char_id, same_name.char_id).shared_ancestors
    assert any("Remaining parentage is unknown" in line for line in lineage_lines(graph, first.char_id))
    assert "do not establish kinship" in comparison_lines(graph, first.char_id, peer.char_id)[0]


def test_dangling_id_is_reported_but_is_not_a_bridge_or_confirmed_common_ancestor() -> None:
    world = _world("ada", "bea", "older")
    _birth(world, "ada_birth", "ada", "lost_person")
    _birth(world, "bea_birth", "bea", "lost_person")
    _birth(world, "lost_birth", "lost_person", "older")
    graph = build_kinship_index(world)
    assert graph.ancestors("ada").missing_ids == ("lost_person",)
    assert graph.ancestors("ada").generations == {"lost_person": 1}
    assert graph.descendants("older").generations == {"lost_person": 1}
    assert graph.compare("ada", "bea").unresolved_shared_ids == ("lost_person",)
    assert not graph.compare("ada", "bea").shared_ancestors
    assert graph.compare("ada", "older").lineal_relation is None
    rendered = "\n".join(lineage_lines(graph, "ada") + comparison_lines(graph, "ada", "bea"))
    assert "Missing person record (ID: lost_person)" in rendered
    assert "do not establish a common ancestor" in rendered
    assert "Older" not in rendered


def test_cyclic_edges_are_quarantined_without_deleting_valid_branches() -> None:
    world = _world("a", "b", "c", "outside", "child", "self", "loop1", "loop2")
    _parents(world, "a", "b", "outside")
    _parents(world, "b", "c")
    _parents(world, "c", "a")
    _parents(world, "child", "a")
    _parents(world, "self", "self", "outside")
    _parents(world, "loop1", "loop2")
    _parents(world, "loop2", "loop1")
    graph = build_kinship_index(world)
    assert graph.parents == {"a": ("outside",), "child": ("a",), "self": ("outside",)}
    assert graph.ancestors("a").paths_to("outside") == (("a", "outside"),)
    assert graph.descendants("outside").paths_to("child") == (("outside", "a", "child"),)
    assert len([issue for issue in graph.issues if issue.kind == "cycle"]) == 5
    assert "Cyclic parentage references" in "\n".join(lineage_lines(graph, "child"))
    assert graph.compare("b", "c").lineal_relation is None


@given(st.sets(st.tuples(st.integers(0, 5), st.integers(0, 5))))
@settings(max_examples=80, deadline=None)
def test_cycle_detection_matches_independent_reachability(edges) -> None:
    actual = {(str(child), str(parent)): () for child, parent in edges}
    expected = set()
    for child, parent in edges:
        seen = {parent}
        while True:
            expanded = seen | {right for left, right in edges if left in seen}
            if expanded == seen:
                break
            seen = expanded
        if child in seen:
            expected.add((str(child), str(parent)))
    assert _cyclic_links(actual) == expected


def test_deeper_than_python_recursion_limit_and_order_stable() -> None:
    total = 1260
    ids = [f"id{i:04d}" for i in range(total)]
    world = _world(*ids)
    for index, char_id in enumerate(ids[:-1]):
        _parents(world, char_id, ids[index + 1])
    graph = build_kinship_index(world)
    assert graph.ancestors(ids[0]).paths_to(ids[-1]) == (tuple(ids),)
    assert graph.descendants(ids[-1]).generations[ids[0]] == total - 1
    world.characters.reverse()
    assert build_kinship_index(world) == graph


def test_complete_conflicting_births_retain_only_agreement_and_exclude_extra_tag() -> None:
    world = _world("child", "agreed", "first", "second", "tag_only")
    _birth(world, "one", "child", "agreed", "first")
    _birth(world, "two", "child", "agreed", "second")
    _parents(world, "child", "tag_only")
    graph = build_kinship_index(world)
    assert graph.parents == {"child": ("agreed",)}
    assert graph.evidence["child", "agreed"] == (ParentageSource("birth", "one"), ParentageSource("birth", "two"))
    assert len(graph.issues) == 1
    assert graph.issues[0].kind == "conflict"
    assert not build_family_tree(world).couples


def test_malformed_birth_does_not_reassign_child_or_pad_explicit_parent_ids() -> None:
    world = _world("child", "contradiction", "known", "other", "not_parent", "inconsistent")
    _birth(world, "partial", "child", "known", "other", params={"child_id": "child", "parent_ids": ["known", None]})
    _birth(world, "wrong", "contradiction", "known", "other",
           params={"child_id": "not_parent", "parent_ids": ["known", "other"]})
    _birth(world, "both", "inconsistent", "known", "other",
           params={"child_id": "inconsistent", "parent_ids": ["known", "not_parent"]})
    graph = build_kinship_index(world)
    assert graph.parents == {"child": ("known",), "inconsistent": ("known",)}
    assert {issue.kind for issue in graph.issues} == {"conflict", "incomplete_record"}


def test_three_parent_claims_without_complete_record_are_not_arbitrarily_resolved() -> None:
    world = _world("child", "a", "b", "c")
    _parents(world, "child", "a", "b", "c")
    graph = build_kinship_index(world)
    assert "child" not in graph.parents
    assert graph.issues[0].kind == "conflict"


@pytest.mark.parametrize("version", [8, 9])
def test_legacy_save_parent_roles_and_tag_only_edges_round_trip(tmp_path, version) -> None:
    world = _world("child", "first", "second", "oldest")
    _birth(world, "legacy_birth", "child", "first", "second", params={})
    _parents(world, "first", "oldest")
    sim = Simulator(world, seed=11)
    legacy = sim.to_dict()
    legacy["schema_version"] = version
    for character in legacy["characters"]:
        character.pop("relationship_details")  # exercise the stored legacy directional tags
    if version == 8:
        legacy["world"].pop("world_arcs", None)
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps(legacy))
    loaded = load_simulation(str(path))
    assert loaded is not None
    before = loaded.to_dict()
    graph = build_kinship_index(loaded.world)
    assert graph.parents["child"] == ("first", "second")
    assert graph.ancestors("child").paths_to("oldest") == (("child", "first", "oldest"),)
    assert loaded.to_dict() == before
    saved = tmp_path / "resaved.json"
    assert save_simulation(loaded, str(saved))
    snapshot = json.loads(saved.read_text())
    assert snapshot == before
    assert snapshot["schema_version"] == 9
    assert "kinship" not in snapshot and "kinship" not in snapshot["world"]


def _make_cli_case(tmp_path: Path, locale: str) -> tuple[Path, Path]:
    world = _world("ada", "bea", "cora", "old", "missing", "separate")
    ada, bea, cora, old, lost, separate = world.characters
    old.alive = False
    separate.name = ada.name  # display names are not identity
    _parents(world, bea.char_id, cora.char_id)
    _parents(world, cora.char_id, old.char_id)
    _birth(world, "ada_birth", ada.char_id, cora.char_id, lost.char_id)
    world.remove_character(lost.char_id)
    set_locale(locale)
    path, after = tmp_path / "old.json", tmp_path / "resaved.json"
    assert save_simulation(Simulator(world, seed=17), str(path))
    return path, after


@pytest.mark.parametrize(("locale", "findings"), [
    ("en", ("Kinship records for Ada", "Common ancestors supported by the records", "Cora", "Old (deceased)",
            "Missing person record (ID: missing)", "birth record", "parent/child tag",
            "Choose a different person", "Parents: Cora")),
    ("ja", ("Adaの血縁記録", "記録で確認できる共通祖先", "Cora", "Old（故人）", "人物記録なし（ID: missing）",
            "出生記録", "親・子タグ", "別の人物を選んでください", "親: Cora")),
])
def test_actual_main_cli_family_tree_pair_roster_and_resave(tmp_path, locale, findings) -> None:
    path, after = _make_cli_case(tmp_path, locale)
    script = f"3\n{path}\n12\n²\n１\n1\n２\n\n11\n1\n\n19\n{after}\n\n25\n6\n"
    process = subprocess.run(
        [sys.executable, "-m", "fantasy_simulator"], input=script, capture_output=True, text=True,
        cwd=Path(__file__).resolve().parents[1], timeout=20,
        env={**os.environ, "FANTASY_SIMULATOR_INPUT_BACKEND": "std", "FANTASY_SIMULATOR_UI_BACKEND": "print"},
    )
    assert process.returncode == 0, process.stderr
    output = " ".join(process.stdout.split())
    for finding in findings:
        assert finding in output, finding
    assert not re.search(r"\bkinship\.[a-z_]+", output)
    assert json.loads(path.read_text()) == json.loads(after.read_text())


def test_queries_do_not_change_standard_simulation_replay() -> None:
    world = _world("a", "b", "parent")
    _parents(world, "a", "parent")
    _parents(world, "b", "parent")
    sim = Simulator(world, seed=19)
    state = sim.to_dict()
    control = Simulator.from_dict(state)
    graph = build_kinship_index(world)
    lineage_lines(graph, "a")
    comparison_lines(graph, "a", "b")
    assert sim.to_dict() == state
    sim.advance_years(1)
    control.advance_years(1)
    assert sim.to_dict() == control.to_dict()


def test_translation_keys_and_placeholders_match() -> None:
    from fantasy_simulator.i18n.kinship import KINSHIP_EN, KINSHIP_JA

    fmt = Formatter()
    assert KINSHIP_EN.keys() == KINSHIP_JA.keys()
    for key in KINSHIP_EN:
        en = {field for _, field, _, _ in fmt.parse(KINSHIP_EN[key]) if field is not None}
        ja = {field for _, field, _, _ in fmt.parse(KINSHIP_JA[key]) if field is not None}
        assert en == ja, key
