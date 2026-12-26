"""Persistence checks for the ordered history that drives grammar and inscriptions."""

from __future__ import annotations

import json

import pytest

from fantasy_simulator.language.grammar_schema import UtteranceFrame
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.persistence.save_load import load_simulation_with_reason, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World
from fantasy_simulator.world_language.inscriptions import grammar_for


@pytest.mark.parametrize("kind, fields", [
    ("syntax", {"parameter": "clause_order", "value": "SVV"}),
    ("syntax", {"parameter": "drops_subject", "value": "true", "unknown": "yes"}),
    ("lexical", {"root_key": "gate"}),
    ("lexical", {"root_key": "absent", "form": "bar"}),
    ("lexical", {"root_key": "gate", "form": "a b"}),
    ("morphology", {"form": "in"}),
    ("morphology", {"morpheme_key": "ACC", "applies_to": "verb"}),
    ("morphology", {"morpheme_key": "X", "position": "suffix"}),
    ("borrowing", {"root_key": "gate", "form": "bar", "source_language_key": "quenic"}),
])
def test_invalid_change_is_rejected_before_loading_or_writing_an_artifact(tmp_path, kind, fields):
    world = World()
    path = tmp_path / "history.json"
    assert save_simulation(Simulator(world, seed=11), str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    bad = Change(world.year, "khazic", kind=kind, payload=fields)
    data["world"]["language_evolution_history"].append(bad.to_dict())
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_simulation_with_reason(str(path)) == (None, "corrupted")
    world.language_evolution_history.append(bad)
    with pytest.raises(ValueError):
        world.to_dict()


@pytest.mark.parametrize("patch", [
    {"year": True}, {"year": 999.75}, {"year": 998},
    {"language_key": "ghost"}, {"rule_position": "before"}, {"source_token": None},
    {"rule_before": "unknown"}, {"payload": {"root_key": "gate"}},
])
def test_ordinary_histories_validate_dates_references_and_rules_without_a_split(patch):
    data = World().to_dict()
    first = Change(999, "khazic", "p", "b").to_dict()
    second = Change(1000, "khazic", "k", "g").to_dict()
    data["language_evolution_history"] = [first, {**second, **patch}]
    with pytest.raises(ValueError):
        World.from_dict(data)


def test_grammar_history_cannot_include_future_changes():
    world = World()
    data = world.to_dict()
    data["language_evolution_history"] = [Change(
        world.year + 1, "khazic", kind="lexical", payload={"root_key": "gate", "form": "tor"},
    ).to_dict()]
    with pytest.raises(ValueError, match="future"):
        World.from_dict(data)


def test_borrowing_uses_the_exact_source_prefix_even_for_changes_in_the_same_year():
    world = World()
    grammar = grammar_for(world)
    loan = grammar.borrowing("quenic", "gate", source_language="khazic", source_root="gate", year=world.year)
    same_year = Change(world.year, "khazic", kind="lexical", payload={"root_key": "gate", "form": "tor"})
    world.language_evolution_history.extend([loan, same_year])
    persisted = world.to_dict()
    restored = World.from_dict(persisted)
    assert grammar_for(restored).lexeme("quenic", "gate").surface == loan.payload["form"]
    persisted["language_evolution_history"].reverse()
    with pytest.raises(ValueError, match="source"):
        World.from_dict(persisted)


def test_existing_g1_donor_reference_still_loads_and_unsafe_edit_is_rejected_atomically():
    world = World()
    loan = grammar_for(world).borrowing(
        "quenic", "gate", source_language="khazic", source_root="gate", year=world.year,
    )
    loan.payload["source_stage_id"] = "g1:0:51264e2876a12619"
    world.language_evolution_history.append(loan)
    world = World.from_dict(world.to_dict())
    before = world.to_dict()
    bundle = world.setting_bundle
    language = next(lang for lang in bundle.world_definition.languages if lang.language_key == "khazic")
    language.display_name = "Edited"
    with pytest.raises(ValueError, match="source"):
        world.setting_bundle = bundle
    assert world.to_dict() == before


def test_named_slots_work_in_every_accepted_frame_role_and_keep_gloss_alignment():
    world = World()
    bundle = world.setting_bundle
    roles = {"agent": "$who", "agent_adj": "$title", "agent_gen": "$clan", "patient": "gate",
             "place": "$site", "adposition": "$at", "adverb": "$when"}
    frame = UtteranceFrame("visit", "open", roles)
    bundle.world_definition.utterance_frames.append(frame)
    world.setting_bundle = bundle
    grammar = grammar_for(World.from_dict(world.to_dict()))
    bindings = {"who": "Tam", "title": "Elder", "clan": "Ona", "site": "Grey Pass", "at": "by", "when": "dawn"}
    for language in grammar.lexicon.languages:
        text = grammar.utterance(language, "visit", year=world.year, bindings=bindings)
        names = [t for t in text.tokens if t.root_keys == ("name",)]
        assert sorted(t.surface for t in names) == sorted(bindings.values())
        assert all(t.segments == t.glosses == t.glosses_ja == (t.surface,) for t in names)
    with pytest.raises(ValueError):
        grammar.utterance("khazic", "visit", year=world.year, bindings={**bindings, "site": ""})


def test_negative_frame_requires_a_negation_particle_even_if_no_role_mentions_it():
    world = World()
    bundle = world.setting_bundle
    definition = bundle.world_definition
    definition.utterance_frames = [UtteranceFrame("deny", "open", {"agent": "$who"}, polarity="negative")]
    definition.semantic_roots = [root for root in definition.semantic_roots if root.root_key != "not"]
    with pytest.raises(ValueError, match="negation"):
        world.setting_bundle = bundle
