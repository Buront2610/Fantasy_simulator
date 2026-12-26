"""Authoring previews must agree with the history validated by a running world."""

from __future__ import annotations

import json

import pytest

from fantasy_simulator.content.__main__ import main
from fantasy_simulator.language.khazic import RIDGE, VALLEY
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.world import World
from fantasy_simulator.world_language.inscriptions import grammar_for


def _history(tmp_path, *records):
    path = tmp_path / "history.json"
    path.write_text(json.dumps([record.to_dict() for record in records]), encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("command", ["preview-lexicon", "preview-utterance", "export-language"])
def test_preview_rejects_a_donor_from_later_in_the_same_year(tmp_path, capsys, command):
    grammar = grammar_for(World())
    loan = grammar.borrowing("quenic", "gate", source_language="khazic", source_root="gate", year=1000)
    new = Change(1000, "khazic", kind="lexical", payload={"root_key": "gate", "form": "tor"})
    args = [command, "--language", "quenic", "--root", "gate", "--json", "--history"]
    assert main([*args, _history(tmp_path, loan, new)]) == 0
    assert json.loads(capsys.readouterr().out)
    assert main([*args, _history(tmp_path, new, loan)]) == 1
    result = capsys.readouterr()
    assert "source" in result.err and not result.out


def test_preview_all_dialects_filters_at_the_requested_year(capsys):
    args = ["preview-lexicon", "--root", "gate", "--grey-pass", "--json", "--year"]
    for year in ("999", "1000"):
        assert main([*args, year]) == 0
        languages = {row["language"] for row in json.loads(capsys.readouterr().out)}
        assert "khazic" in languages
        assert languages & {VALLEY, RIDGE} == ({VALLEY, RIDGE} if year == "1000" else set())
    assert main([*args, "999", "--language", RIDGE]) == 1
    assert "did not exist" in capsys.readouterr().err


def test_history_covers_the_whole_document_but_the_requested_year_only_limits_the_output(tmp_path, capsys):
    future = Change(1050, "khazic", kind="lexical", payload={"root_key": "gate", "form": "tor"})
    args = ["preview-lexicon", "--root", "gate", "--language", "khazic", "--year", "1000", "--json"]
    assert main(args) == 0
    initial = capsys.readouterr().out
    assert main([*args, "--history", _history(tmp_path, future)]) == 0
    assert capsys.readouterr().out == initial
    future.payload["root_key"] = "absent"
    assert main([*args, "--history", _history(tmp_path, future)]) == 1
    assert not capsys.readouterr().out
