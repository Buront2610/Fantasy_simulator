from __future__ import annotations

import json

import pytest

from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.persistence.migrations import _migrate_v8_to_v9
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation.world_change_driver import generate_war_arc_pulse
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World


class BattlePulseRng:
    def choice(self, values):
        return list(values)[0]

    def random(self) -> float:
        return 0.95

    def getrandbits(self, _bits: int) -> int:
        return 12345


def test_war_declaration_creates_persistent_world_arc_and_roundtrips(tmp_path) -> None:
    world = World()
    declared = world.apply_war_declaration(
        "stormwatch_wardens",
        "silverbrook_merchant_league",
        location_ids=("loc_aethoria_capital", "loc_silverbrook"),
        month=2,
        day=3,
    )

    assert len(world.world_arcs) == 1
    arc = world.world_arcs[0]
    assert arc.kind == "war"
    assert arc.phase == "active"
    assert arc.cause_event_id == declared.record_id
    assert arc.related_event_ids == [declared.record_id]
    assert arc.location_ids == ("loc_aethoria_capital", "loc_silverbrook")
    assert [(record.cause_key, record.cause_event_id) for record in world.language_evolution_history] == [
        ("war_declared", declared.record_id)
    ]

    path = tmp_path / "world-arc-roundtrip.json"
    assert save_simulation(Simulator(world, seed=0), str(path)) is True
    restored = load_simulation(str(path))

    assert restored is not None
    assert [item.to_dict() for item in restored.world.world_arcs] == [arc.to_dict()]


def test_war_arc_pulse_records_battle_with_cause_link_and_pressure() -> None:
    world = World()
    declared = world.apply_war_declaration(
        "stormwatch_wardens",
        "silverbrook_merchant_league",
        location_ids=("loc_aethoria_capital", "loc_silverbrook"),
        month=2,
        day=3,
    )
    location = world.get_location_by_id("loc_aethoria_capital")
    assert location is not None
    before = (location.danger, location.rumor_heat, location.safety, location.mood, location.road_condition)

    battle = generate_war_arc_pulse(world, month=3, day=4, rng=BattlePulseRng())

    assert battle is not None
    assert battle.kind == "war_battle"
    assert battle.render_params["cause_event_id"] == declared.record_id
    assert battle.render_params["combat_log"]
    assert {"round_number", "dice", "skill_key", "damage"} <= set(battle.render_params["combat_log"][0])
    assert battle.render_params["winner_faction_id"] in {
        "stormwatch_wardens",
        "silverbrook_merchant_league",
    }
    assert battle.record_id in world.world_arcs[0].related_event_ids
    assert world.world_arcs[0].related_event_ids == [declared.record_id, battle.record_id]
    assert "war" in battle.tags
    assert "battle" in battle.tags
    assert location.danger > before[0]
    assert location.rumor_heat > before[1]
    assert location.safety < before[2]
    assert location.mood < before[3]
    assert location.road_condition < before[4]
    assert [(record.cause_key, record.cause_event_id) for record in world.language_evolution_history] == [
        ("war_declared", declared.record_id),
        ("war_battle", battle.record_id),
    ]


def test_v8_to_v9_migration_reconstructs_war_arcs_from_event_records() -> None:
    world = World()
    declared = world.apply_war_declaration(
        "stormwatch_wardens",
        "silverbrook_merchant_league",
        location_ids=("loc_aethoria_capital", "loc_silverbrook"),
        month=2,
        day=3,
    )
    ended = world.apply_war_ended(
        "silverbrook_merchant_league",
        "stormwatch_wardens",
        location_ids=("loc_silverbrook", "loc_aethoria_capital"),
        month=4,
        day=5,
        cause_event_id=declared.record_id,
    )
    payload = {
        "schema_version": 8,
        "characters": [],
        "world": {
            "event_records": [record.to_dict() for record in world.event_records],
        },
    }

    migrated = _migrate_v8_to_v9(json.loads(json.dumps(payload)))

    assert migrated["schema_version"] == 9
    assert len(migrated["world"]["world_arcs"]) == 1
    arc = migrated["world"]["world_arcs"][0]
    assert arc["phase"] == "resolved"
    assert arc["cause_event_id"] == declared.record_id
    assert arc["related_event_ids"] == [declared.record_id, ended.record_id]


def test_v8_to_v9_migration_does_not_attach_unrelated_same_location_events_to_war_arc() -> None:
    declared = WorldEventRecord(
        record_id="war_declared",
        kind="war_declared",
        year=1000,
        render_params={
            "aggressor_faction_id": "stormwatch_wardens",
            "target_faction_id": "silverbrook_merchant_league",
            "location_ids": ["loc_aethoria_capital"],
        },
    )
    birth = WorldEventRecord(
        record_id="same_location_birth",
        kind="birth",
        year=1000,
        render_params={"location_id": "loc_aethoria_capital"},
    )
    battle = WorldEventRecord(
        record_id="same_location_battle",
        kind="war_battle",
        year=1000,
        render_params={"location_id": "loc_aethoria_capital"},
    )
    ended = WorldEventRecord(
        record_id="war_ended",
        kind="war_ended",
        year=1000,
        render_params={
            "aggressor_faction_id": "stormwatch_wardens",
            "target_faction_id": "silverbrook_merchant_league",
            "location_ids": ["loc_aethoria_capital"],
        },
    )
    payload = {
        "schema_version": 8,
        "characters": [],
        "world": {
            "event_records": [
                declared.to_dict(),
                birth.to_dict(),
                battle.to_dict(),
                ended.to_dict(),
            ],
        },
    }

    migrated = _migrate_v8_to_v9(json.loads(json.dumps(payload)))

    arc = migrated["world"]["world_arcs"][0]
    assert arc["related_event_ids"] == [declared.record_id, battle.record_id, ended.record_id]
    assert birth.record_id not in arc["related_event_ids"]


def _war_world() -> World:
    world = World()
    world.apply_war_declaration(
        "stormwatch_wardens", "silverbrook_merchant_league", location_ids=("loc_silverbrook",),
    )
    return world


@pytest.mark.parametrize("bad", [
    {"participant_faction_ids": []},
    {"participant_faction_ids": ["stormwatch_wardens"]},
    {"participant_faction_ids": ["stormwatch_wardens", "stormwatch_wardens"]},
    {"participant_faction_ids": ["silverbrook_merchant_league", "stormwatch_wardens"]},
    {"cause_event_id": "missing"},
    {"location_ids": ["loc_aethoria_capital"]},
    {"phase": "resolved"},
    {"phase": "unknown"},
    {"related_event_ids": ["missing"]},
    {"metadata": {"resolution_record_id": "orphan"}},
    {"start_year": True}, {"start_month": 1.1}, {"start_day": 0},
    {"last_year": 1001}, {"last_month": 2}, {"last_day": 3},
])
def test_war_arc_rejects_corrupt_progress_before_next_war_tick(bad) -> None:
    saved = _war_world().to_dict()
    saved["world_arcs"][0].update(bad)
    with pytest.raises(ValueError):
        World.from_dict(saved)


def test_war_arc_checks_duplicate_ids_active_pairs_and_shape() -> None:
    saved = _war_world().to_dict()
    arc, = saved["world_arcs"]
    for broken in ({}, [arc, arc], [arc, dict(arc, arc_id="other")]):
        with pytest.raises(ValueError):
            World.from_dict({**saved, "world_arcs": broken})
    arc["related_event_ids"] *= 2
    with pytest.raises(ValueError, match="duplicate"):
        World.from_dict(saved)


def test_war_arc_evidence_checked_on_world_and_simulator_write(tmp_path) -> None:
    world = _war_world()
    game = Simulator(world, seed=19)
    path = tmp_path / "war.json"
    assert save_simulation(game, str(path))
    original = path.read_bytes()
    world.world_arcs[0].participant_faction_ids = ("stormwatch_wardens",)
    with pytest.raises(ValueError, match="participants"):
        world.to_dict()
    with pytest.raises(ValueError, match="participants"):
        game.to_dict()
    assert not save_simulation(game, str(path))
    assert path.read_bytes() == original


def test_migration_reuses_one_war_until_peace_and_starts_a_fresh_one_afterwards() -> None:
    world = _war_world()
    a, b = world.world_arcs[0].participant_faction_ids
    renewed = world.apply_war_declaration(b, a, month=3)
    peace = world.apply_war_ended(a, b, month=4)
    again = world.apply_war_declaration(a, b, month=6)
    saved = world.to_dict()
    saved.pop("world_arcs")
    migrated = _migrate_v8_to_v9({"schema_version": 8, "world": saved, "characters": []})
    game = World.from_dict(migrated["world"])
    past, active = game.world_arcs
    assert past.related_event_ids == [past.cause_event_id, renewed.record_id, peace.record_id]
    assert past.phase == "resolved"
    assert active.phase == "active" and active.related_event_ids == [again.record_id]
    assert game.to_dict()["world_arcs"] == migrated["world"]["world_arcs"]
    bad = game.to_dict()
    bad["world_arcs"][0]["metadata"]["resolution_record_id"] = renewed.record_id
    with pytest.raises(ValueError, match="resolution"):
        World.from_dict(bad)
