"""Authoring and save boundaries must agree on what a sound change means."""

from __future__ import annotations

import json

import pytest

from fantasy_simulator.content.__main__ import main
from fantasy_simulator.content.setting_bundle import LanguageDefinition
from fantasy_simulator.world import World


@pytest.mark.parametrize("group", ["sound_change_rules", "evolution_rule_pool"])
def test_segment_targets_are_never_read_as_deletion(tmp_path, capsys, group):
    bundle = World().setting_bundle.to_dict()
    language = next(row for row in bundle["world_definition"]["languages"] if row["language_key"] == "khazic")
    rule = {"rule_key": "voice", "source": "p", "target_segments": ["b"]}
    language[group] = [rule]
    path = tmp_path / "mixed.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")
    assert main(["trace-sound-changes", str(path), "--language", "khazic", "--text", "pa"]) == 1
    result = capsys.readouterr()
    assert not result.out and "target_segments" in result.err


@pytest.mark.parametrize("marker,value", [
    ("phonology_version", 2), ("phonology_version", True), ("lexicon_version", "1"),
    ("segment_spellings", {"th": "θ"}), ("lexemes", [{"key": "name"}]),
])
def test_embedded_language_cannot_silently_lose_a_different_inventory(marker, value):
    data = World().to_dict()
    data["setting_bundle"]["world_definition"]["languages"][0][marker] = value
    with pytest.raises(ValueError, match=marker):
        World.from_dict(data)


def test_loading_cannot_discard_founding_stages_from_another_lexicon():
    data = World().to_dict()
    data["language_lexical_origins"] = {"khazic": {"stage_id": "original"}}
    with pytest.raises(ValueError, match="language_lexical_origins"):
        World.from_dict(data)


@pytest.mark.parametrize("bad_rule", [
    {"source_segments": ["p"], "source": "p", "target": "b"},
    {"source": ["p"], "target": "b"},
    {"source": "p", "target": None},
    {"source": "p", "target": ["b"]},
    {"source": "p", "target": "b", "weight": None},
    None,
])
def test_a_malformed_rule_is_not_coerced_to_printable_text(bad_rule):
    with pytest.raises(ValueError):
        LanguageDefinition.from_dict({"language_key": "parent", "sound_change_rules": [bad_rule]})


def test_a_legacy_shift_requires_an_actual_spelling():
    with pytest.raises(ValueError, match="sound_shifts"):
        LanguageDefinition.from_dict({"language_key": "parent", "sound_shifts": {"p": ["b"]}})


def test_unversioned_rules_and_explicit_version_one_keep_deletions_and_order():
    original = {"language_key": "parent", "sound_shifts": {"p": "b", "b": "v"},
                "sound_change_rules": [{"source": "a", "target": ""}, {"source": "t"}]}
    implicit = LanguageDefinition.from_dict(original)
    payload = dict(original, phonology_version=1, lexicon_version=1, lexemes=[], segment_spellings={})
    explicit = LanguageDefinition.from_dict(payload)
    assert explicit == implicit
    assert list(explicit.to_dict()["sound_shifts"]) == ["p", "b"]
    assert [rule.target for rule in explicit.sound_change_rules] == ["", ""]
