"""Seeded replay compares the game, its causal graph and its complete saved representation."""

from __future__ import annotations

import json
from random import Random

import pytest

from fantasy_simulator.content.setting_bundle import CalendarDefinition, CalendarMonthDefinition
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import generate_record_id


def _seeded_simulation(seed: int) -> Simulator:
    return Simulator(_build_default_world(12, seed=seed), seed=1000 + seed, world_changes_per_year=1)


@pytest.mark.parametrize("seed, years, extra_days", [(17, 1, 0), (11, 10, 0), (38, 10, 17)])
def test_seeded_simulation_replays_before_and_after_a_real_save(tmp_path, seed, years, extra_days) -> None:
    direct, branch = _seeded_simulation(seed), _seeded_simulation(seed)
    for sim in (direct, branch):
        sim.advance_years(years)
        sim.advance_days(extra_days)
    assert direct.to_dict() == branch.to_dict()

    before, after = tmp_path / "branch.json", tmp_path / "restored.json"
    assert save_simulation(branch, str(before))
    restored = load_simulation(str(before))
    assert restored is not None
    assert save_simulation(restored, str(after))
    assert json.loads(before.read_text(encoding="utf-8")) == json.loads(after.read_text(encoding="utf-8"))

    for sim in (direct, restored):
        sim.advance_days(10 * 360 - extra_days)
    uninterrupted, resumed = direct.world.event_records, restored.world.event_records
    assert [(r.kind, r.year, r.month, r.day, r.description) for r in uninterrupted] == [
        (r.kind, r.year, r.month, r.day, r.description) for r in resumed
    ]
    assert [(r.record_id, r.cause_event_ids) for r in uninterrupted] == [
        (r.record_id, r.cause_event_ids) for r in resumed
    ]
    assert direct.world._world_era_runtime() == restored.world._world_era_runtime()
    assert direct.to_dict() == restored.to_dict()


def test_natural_changes_use_the_recording_clock_and_dedicated_id_stream() -> None:
    world = World()
    sim = Simulator(
        world, seed=12, events_per_year=0, adventure_steps_per_year=0, world_changes_per_year=48,
        population_maintenance_enabled=False,
    )
    expected_ids = Random()
    expected_ids.setstate(sim.id_rng.getstate())
    original_calendar = world.calendar_definition.calendar_key
    sim.advance_years(1)
    changes = [record for record in world.event_records if "world_change" in record.tags]
    assert {"war_declared", "war_battle", "civilization_phase_drifted", "location_renamed"} <= {
        record.kind for record in changes
    }
    for record in changes:
        assert record.record_id == generate_record_id(expected_ids)
        assert record.absolute_day == (record.month - 1) * 30 + record.day
        assert record.calendar_key == original_calendar
        assert world.get_event_by_id(record.record_id) is record

    world.apply_calendar_definition(CalendarDefinition(
        calendar_key="starfall",
        display_name="Starfall Cycle",
        months=[
            CalendarMonthDefinition("wane", "Wane", 20, season="winter"),
            CalendarMonthDefinition("wax", "Wax", 25, season="summer"),
        ],
    ))
    sim.world_changes_per_year = world.days_per_year
    sim.advance_days(1)
    change = world.event_records[-1]
    assert change.absolute_day == 361
    assert change.calendar_key == "starfall"
    assert change.record_id == generate_record_id(expected_ids)
    rumor = next(r for r in world.rumors if r.source_event_id == change.record_id and r.tracked)
    assert (rumor.created_absolute_day, rumor.created_calendar_key) == (361, "starfall")
    assert all(world.get_event_by_id(arc.cause_event_id) for arc in world.world_arcs)


def test_world_change_rollback_restores_dedicated_id_stream(monkeypatch) -> None:
    sim = Simulator(World(), seed=7)
    world, route = sim.world, sim.world.routes[0]
    before = sim.id_rng.getstate()
    original_record = world.record_event

    def fail_after_append(record):
        original_record(record)
        raise RuntimeError("interrupted append")

    monkeypatch.setattr(world, "record_event", fail_after_append)
    with pytest.raises(RuntimeError, match="interrupted append"):
        world.apply_route_blocked_change(route.route_id, True, recording=sim._world_change_recording())
    assert world.event_records == []
    assert not route.blocked
    assert sim.id_rng.getstate() == before


def test_unseeded_games_do_not_replay_an_explicit_zero_seed():
    first = Simulator(World())
    second = Simulator(World())
    zero = Simulator(World(), seed=0)
    assert zero.id_rng.getstate() == Random(0x5EED5EED).getstate()
    assert len({first.id_rng.getstate(), second.id_rng.getstate(), zero.id_rng.getstate()}) == 3
    restored = Simulator.from_dict(first.to_dict())
    assert generate_record_id(first.id_rng) == generate_record_id(restored.id_rng)
    assert first.rng.getstate() == restored.rng.getstate()


@pytest.mark.parametrize("field", ["rng_state", "id_rng_state"])
@pytest.mark.parametrize("damage", ["missing", "malformed", "negative_word", "invalid_cache"])
def test_recovery_preserves_the_other_stream_and_replays_consistently(tmp_path, field, damage):
    sim = _seeded_simulation(17)
    sim.advance_days(80)
    data = sim.to_dict()
    version, words, _ = sim.rng.getstate()
    if damage == "missing":
        del data[field]
    elif damage == "malformed":
        data[field] = "INVALID_STATE_DATA"
    elif damage == "negative_word":
        data[field] = repr((version, (-1, *words[1:]), None))
    else:
        data[field] = repr((version, words, {"invalid": True}))

    path = tmp_path / "recover.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    restored = load_simulation(str(path))
    assert restored is not None
    other = "rng_state" if field == "id_rng_state" else "id_rng_state"
    recovered = restored.to_dict()
    assert recovered[other] == data[other]
    assert recovered[field] != data.get(field)
    again = Simulator.from_dict(data)
    assert recovered == again.to_dict()
    for branch in (restored, again):
        branch.advance_days(40)
    assert restored.to_dict() == again.to_dict()
