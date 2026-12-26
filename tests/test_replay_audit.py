"""The long replay compares with the running game, including adjacent checkpoints."""

import json
import sys

import pytest

from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.i18n import get_locale, use_locale
from fantasy_simulator.simulation import Simulator
from scripts import replay_audit


def test_adjacent_years_share_the_same_uninterrupted_game(monkeypatch, tmp_path):
    root = tmp_path / "audit"
    monkeypatch.setattr(sys, "argv", ["audit", "--seeds", "7", "--years", "1", "2", "--output", str(root)])
    with use_locale("en"):
        replay_audit.main()
        assert get_locale() == "en"
    first, second = [json.loads((root / f"s7-{n}" / "result.json").read_bytes()) for n in (1, 2)]
    assert first["direct_next"] == first["resumed_next"] == second["original"] == second["restored"]
    assert second["elapsed_days"] == first["elapsed_days"] + first["days_per_year"]
    with pytest.raises(SystemExit):
        replay_audit.main()
    assert second == json.loads((root / "s7-2" / "result.json").read_bytes())


def test_divergence_keeps_the_file_and_both_results(monkeypatch, tmp_path):
    sim = Simulator(campaign_world(12, 17), seed=1017, world_changes_per_year=1)
    load = replay_audit.load_simulation_with_reason

    def advance_extra_day(*args, **kwargs):
        resumed, reason = load(*args, **kwargs)
        resumed.advance_days(1)
        return resumed, reason

    monkeypatch.setattr(replay_audit, "load_simulation_with_reason", advance_extra_day)
    folder = tmp_path / "result"
    with pytest.raises(ValueError, match="diverged"):
        replay_audit.checkpoint(sim, 17, 1, folder)
    row = json.loads((folder / "result.json").read_bytes())
    assert (folder / "world.json").stat().st_size == row["size"]
    assert row["original"] != row["restored"] and row["direct_next"] != row["resumed_next"]


def test_replay_digest_includes_order_of_legacy_substitutions():
    sim = Simulator(campaign_world(12, 17), seed=1017)
    state = sim.to_dict()
    languages = state["world"]["setting_bundle"]["world_definition"]["languages"]
    lang = next(item for item in languages if len(item["sound_shifts"]) > 1)
    lang["sound_shifts"] = dict(reversed(lang["sound_shifts"].items()))
    reordered = Simulator.from_dict(state)
    assert sim.to_dict() == reordered.to_dict()
    assert replay_audit.state_digest(sim) != replay_audit.state_digest(reordered)
