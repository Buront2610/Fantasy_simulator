"""A load reported as successful must not defer malformed counters or IDs to the next day."""

import json

import pytest

from fantasy_simulator.persistence.save_load import load_simulation_with_reason
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.crossroads import new_crossroads


@pytest.fixture(scope="module")
def opening():
    return json.dumps(new_crossroads().to_dict())


@pytest.mark.parametrize("path,value", [
    (("world", "year"), None),
    (("world", "year"), False),
    (("world", "year"), 0.25),
    (("world", "language_origin_year"), "1100"),
    (("events_per_year",), "8"),
    (("adventure_steps_per_year",), None),
    (("world_changes_per_year",), "missing"),
    (("start_year",), "999"),
    (("current_month",), True),
    (("elapsed_days",), 7.2),
    (("starting_population",), False),
    (("population_maintenance_enabled",), "false"),
    (("world", "rumors", 0, "source_event_id"), {}),
    (("world", "rumors", 0, "source_location_id"), []),
    (("characters", 0, "age"), None),
    (("characters", 0, "age"), False),
    (("characters", 0, "race"), {}),
    (("characters", 0, "narrative_state", "active_adventure_id"), {}),
    (("characters", 0, "narrative_state", "active_adventure_id"), "missing"),
    (("characters", 2, "narrative_state", "active_adventure_id"), "missing"),
    (("world", "active_adventures", 1, "steps_taken"), "missing"),
    (("world", "active_adventures", 1, "steps_taken"), -1),
    (("world", "active_adventures", 0, "member_ids"), ["tess", "tess"]),
])
def test_bad_progress_is_rejected_before_resume(opening, tmp_path, path, value):
    payload = json.loads(opening)
    row = payload
    for key in path[:-1]:
        row = row[key]
    row[path[-1]] = value
    with pytest.raises(ValueError):
        Simulator.from_dict(payload)
    file = tmp_path / "progress.json"
    file.write_text(json.dumps(payload), encoding="utf8")
    assert load_simulation_with_reason(str(file), restore_locale=False) == (None, "corrupted")


@pytest.mark.parametrize("target,name,value", [
    ("world", "year", "1000"), ("simulation", "adventure_steps_per_year", True),
    ("member", "active_adventure_id", "missing"), ("member", "age", None), ("member", "race", []),
    ("run", "steps_taken", None), ("rumor", "source_event_id", {}),
])
def test_bad_runtime_state_cannot_be_serialized(opening, target, name, value):
    sim = Simulator.from_dict(json.loads(opening))
    world = sim.world
    objects = dict(world=world, simulation=sim, member=world.characters[0],
                   run=world.active_adventures[0], rumor=world.rumors[0])
    setattr(objects[target], name, value)
    with pytest.raises(ValueError):
        sim.to_dict()


def test_legacy_absent_fields_and_flat_character_are_preserved(opening):
    data = json.loads(opening)
    data.pop("world_changes_per_year")
    data.pop("events_per_year")
    data["adventure_steps_per_year"] = 0
    data["current_month"] = 0
    data["current_day"] = -1
    for actor in data["characters"]:
        actor.pop("narrative_state")
    sim = Simulator.from_dict(data)
    assert (sim.events_per_year, sim.world_changes_per_year, sim.adventure_steps_per_year) == (8, 0, 0)
    assert (sim.current_month, sim.current_day) == (1, 1)
    assert sim.world.characters[0].active_adventure_id == sim.world.active_adventures[0].adventure_id
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()
