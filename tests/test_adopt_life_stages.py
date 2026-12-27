"""Converting an existing world changes one authored rule and leaves the source playable."""

import json
import sys

import pytest

from fantasy_simulator.adventure import create_adventure_run
from fantasy_simulator.character import Character
from fantasy_simulator.character_model.life_stages import can_depart, can_participate, life_stages
from fantasy_simulator.i18n import get_locale, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World
from scripts import adopt_life_stages as tool


@pytest.fixture
def legacy(tmp_path):
    source = tmp_path / "旧世界.json"
    sim = Simulator(World(), seed=14)
    child = Character("Celnaror", 0, "Male", "Elf", "Mage", char_id="kid", location_id="loc_aethoria_capital")
    sim.world.add_character(child, rng=sim.rng)
    sim._apply_seasonal_modifiers(1)
    with use_locale("ja"):
        assert save_simulation(sim, str(source))
    return source, tmp_path / "成長.json"


def test_changes_only_eligibility_preserving_clock_seasons_rng_and_language(legacy):
    source, output = legacy
    before = source.read_bytes()
    with use_locale("en"):
        tool.adopt(source, output)
        assert get_locale() == "en"
        original = load_simulation(str(source))
        assert get_locale() == "ja"
        assert can_depart(original.world.get_character_by_id("kid"), original.world, leader=True)
        expected = original.to_dict()
        assert expected["active_seasonal_deltas"]
        expected["world"]["setting_bundle"]["world_definition"]["lifecycle_minimum_stages"] = {
            "meeting": "apprentice", "skill_training": "apprentice",
        }
        updated = load_simulation(str(output))
        assert updated.to_dict() == expected
        original._revert_seasonal_modifiers()
        updated._revert_seasonal_modifiers()
        assert updated.to_dict()["world"]["grid"] == original.to_dict()["world"]["grid"]
    assert source.read_bytes() == before
    assert json.loads(output.read_bytes())["locale"] == "ja"
    world = updated.world
    child = world.get_character_by_id("kid")
    profile = life_stages(child, world)
    assert profile.rate == 1 and profile.reference is None
    for age in (0, 8, 9, 17, 18):
        child.age = age
        for event in ("meeting", "skill_training"):
            assert can_participate(child, world, event) == (age >= 9)
        assert can_participate(child, world, "battle") == (age >= 18)
        assert can_depart(child, world, leader=True) == (age >= 18)
        assert can_depart(child, world, purpose="study") == (age >= 18)


def test_existing_expedition_is_retained_but_a_new_departure_is_blocked(legacy):
    source, output = legacy
    sim = load_simulation(str(source), restore_locale=False)
    child = sim.world.get_character_by_id("kid")
    run = create_adventure_run(child, sim.world, sim.rng, sim.id_rng)
    child.active_adventure_id = run.adventure_id
    sim.world.add_adventure(run)
    assert save_simulation(sim, str(source))
    tool.adopt(source, output)
    sim = load_simulation(str(output), restore_locale=False)
    child = sim.world.get_character_by_id("kid")
    assert child.active_adventure_id == run.adventure_id
    assert sim.world.get_adventure_by_id(run.adventure_id) is not None
    assert not can_depart(child, sim.world, leader=True)


@pytest.mark.parametrize("setting", ["reference", "minimum", "ratio"])
def test_refuses_any_existing_lifecycle_configuration(tmp_path, setting):
    world = World()
    bundle = world.setting_bundle
    definition = bundle.world_definition
    if setting == "reference":
        definition.lifecycle_reference_lifespan_years = 80
    elif setting == "minimum":
        definition.lifecycle_minimum_stages = {"battle": "prime"}
    else:
        definition.races[-1].maturity_ratio = 0.3
    world.apply_setting_bundle(bundle)
    source, output = tmp_path / "custom.json", tmp_path / "copy.json"
    assert save_simulation(Simulator(world, seed=9), str(source))
    with pytest.raises(ValueError, match="already_configured"):
        tool.adopt(source, output)
    assert not output.exists()


def test_refuses_overwrite_even_if_a_different_writer_wins_the_race(legacy, monkeypatch):
    source, output = legacy
    before = source.read_bytes()
    with pytest.raises(FileExistsError):
        tool.adopt(source, source)

    def competing_writer(sim, path):
        output.write_bytes(b"another save")
        return save_simulation(sim, path)

    monkeypatch.setattr(tool, "save_simulation", competing_writer)
    with pytest.raises(FileExistsError):
        tool.adopt(source, output)
    assert output.read_bytes() == b"another save"
    assert source.read_bytes() == before
    assert set(source.parent.iterdir()) == {source, output}


@pytest.mark.parametrize("failure", ["write_failed", "state_mismatch"])
def test_failed_write_or_verification_publishes_nothing(legacy, monkeypatch, failure):
    source, output = legacy
    before = source.read_bytes()

    def save(sim, path):
        if failure == "write_failed":
            return False
        sim.events_per_year += 1
        return save_simulation(sim, path)

    monkeypatch.setattr(tool, "save_simulation", save)
    with use_locale("en"):
        with pytest.raises(ValueError, match=failure):
            tool.adopt(source, output)
        assert get_locale() == "en"
    assert source.read_bytes() == before
    assert list(source.parent.iterdir()) == [source]


def test_command_reports_load_failure_and_success_as_json(legacy, monkeypatch, capsys):
    source, output = legacy
    monkeypatch.setattr(sys, "argv", ["adopt_life_stages", str(source), str(output)])
    assert tool.main() == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "output": str(output)}
    corrupt = source.parent / "bad.json"
    corrupt.write_bytes(b"{")
    target = source.parent / "other.json"
    monkeypatch.setattr(sys, "argv", ["adopt_life_stages", str(corrupt), str(target)])
    assert tool.main() == 1
    assert json.loads(capsys.readouterr().out) == {"ok": False, "reason": "corrupted"}
    assert not target.exists()
