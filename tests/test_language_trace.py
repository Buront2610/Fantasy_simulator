"""A sound trace must use the same chronologically ordered changes as the dictionary."""

from __future__ import annotations

import json

from fantasy_simulator.content.__main__ import main
from fantasy_simulator.language.khazic import VALLEY
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.world import World
from fantasy_simulator.world_language.inscriptions import grammar_for


def _trace(capsys, *args):
    assert main(["trace-sound-changes", *args]) == 0
    return json.loads(capsys.readouterr().out)


def test_author_can_locate_an_environment_failure_and_a_match_in_the_same_word(tmp_path, capsys):
    records = [
        Change(1001, "khazic", "b", "v", rule_key="older"),
        Change(1002, "khazic", "p", "b", rule_before="vowel", rule_after="vowel", rule_key="between"),
        Change(1002, "khazic", "a", "e", rule_position="initial", rule_key="first"),
        Change(1002, "khazic", "b", "m", rule_after="boundary", rule_key="last"),
    ]
    path = tmp_path / "changes.json"
    path.write_text(json.dumps([r.to_dict() for r in records]), encoding="utf-8")
    args = ["--history", str(path), "--language", "khazic", "--text", "papa"]
    trace = _trace(capsys, *args)
    assert trace["surface"] == "paba"
    before, rule, initial, final = trace["steps"]
    assert before["reason"] == "source_absent"
    assert rule["rule_key"] == "between" and rule["year"] == 1002
    assert rule["matched_sites"] == [2] and rule["blocked_sites"] == [[0, "before"]]
    assert rule["input_segments"] == list("papa") and rule["output_segments"] == list("paba")
    assert initial["reason"] == "conditions_not_met"
    assert initial["blocked_sites"] == [[1, "position"], [3, "position"]]
    assert final["blocked_sites"] == [[2, "after"]]
    assert _trace(capsys, *args, "--year", "1001")["steps"] == [before]


def test_a_late_loan_never_sees_an_old_change_that_applies_to_an_inherited_word(capsys):
    args = ["--language", VALLEY, "--grey-pass", "--year", "1110"]
    gate = _trace(capsys, *args, "--root", "gate")
    fee = _trace(capsys, *args, "--root", "toll_gate")
    assert gate["underlying"] == "bar" and gate["surface"] == "pal"
    assert [step["year"] for step in gate["steps"] if step["matched_sites"]] == [1060, 1090]
    assert fee["underlying"] == fee["surface"] == "war"
    assert fee["source_stage_id"] and fee["introduced_year"] == 1110 and not fee["steps"]
    assert _trace(capsys, *args, "--text", "war")["surface"] == "wal"


def test_static_trace_starts_in_the_parent_and_a_warm_cache_keeps_rule_sites(capsys):
    grammar = grammar_for(World())
    stage = grammar.history.stage("quenic")
    word = grammar.lexeme("quenic", "gate")
    trace = _trace(capsys, "--language", "quenic", "--root", "gate")
    assert trace["surface"] == word.surface and trace["stage_id"] == stage.stage_id
    raw = _trace(capsys, "--language", "quenic", "--text", "dor")
    changes = [s for s in raw["steps"] if s["matched_sites"]]
    assert [s["language"] for s in changes] == ["proto_quenic", "quenic"]
    assert raw["surface"] == "nor"
    engine = grammar.lexicon.engine
    step = next(s for s in stage.steps if s.key == "quenic" and s.rules)
    assert engine.evolve_stage("quenic", "andor", step.rules) == "anor"
    surface, rows = engine.trace_stage("quenic", "andor", step.rules)
    assert surface == "anor" and rows[0].matched_sites == [1]
    assert engine.evolve_stage("quenic", "andor", step.rules) == surface


def test_identity_and_deletion_have_indices_in_the_input_of_each_rule(tmp_path, capsys):
    records = [
        Change(1000, "quenic", "x", "x", rule_key="same"),
        Change(1001, "quenic", "x", "", rule_key="delete"),
        Change(1001, "quenic", "y", "d", rule_key="later"),
    ]
    path = tmp_path / "changes.json"
    path.write_text(json.dumps([r.to_dict() for r in records]), encoding="utf-8")
    trace = _trace(capsys, "--language", "quenic", "--text", "XY", "--history", str(path))
    same, drop, later = trace["steps"][-3:]
    assert same["reason"] == "identity" and same["matched_sites"] == [0]
    assert drop["output_segments"] == ["y"] and later["matched_sites"] == [0]
    assert trace["surface"] == "d"
    assert _trace(capsys, "--language", "khazic", "--text", "PA")["surface"] == "pa"
