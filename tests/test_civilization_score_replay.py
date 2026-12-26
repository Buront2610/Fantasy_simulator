"""A translated score display cannot redirect state after a save or during a drift."""

import pytest

from fantasy_simulator.world import World
from fantasy_simulator.world_dynamics.pressure import _civilization_score_deltas
from fantasy_simulator.world_event.models import WorldEventRecord


def test_world_score_effect_precedes_stale_display_during_pressure_and_replay():
    world = World()
    record = world.apply_civilization_phase_drift("crisis", score_deltas={"safety": -41})
    record.render_params["score_changes"] = [
        {"score_key": "safety", "old_value": 50, "new_value": 17},
        {"score_key": "mood", "old_value": 50, "new_value": 70},
    ]
    saved = World.from_dict(world.to_dict())
    assert _civilization_score_deltas(record) == {"safety": -41}
    assert saved._world_era_runtime().world_scores == world._world_era_runtime().world_scores


def test_legacy_score_values_support_partial_changes_without_deltas():
    world = World()
    world.event_records = [
        WorldEventRecord(
            kind="civilization_phase_drifted",
            render_params={"score_changes": [{"score_key": key, "new_value": value, "delta": -300}]},
        )
        for key, value in [("safety", 15), ("mood", -5), ("safety", 17)]
    ]
    scores = World.from_dict(world.to_dict())._world_era_runtime().world_scores
    assert scores["safety"] == 17
    assert scores["mood"] == 0


@pytest.mark.parametrize("field", ["old_value", "new_value"])
@pytest.mark.parametrize("value", [None, True, "17", 1.5, {}, []])
@pytest.mark.parametrize("legacy", [True, False])
def test_invalid_score_is_rejected_on_both_boundaries(legacy, field, value):
    world = World()
    record = world.apply_civilization_phase_drift("crisis", score_deltas={"safety": -5})
    if legacy:
        record.impacts = []
    payload = world.to_dict()
    raw = payload["event_records"][-1]
    if legacy:
        raw["render_params"]["score_changes"][0][field] = value
        record.render_params["score_changes"][0][field] = value
    else:
        raw["impacts"][-1][field] = value
        record.impacts[-1][field] = value
    with pytest.raises(ValueError, match="world score"):
        World.from_dict(payload)
    with pytest.raises(ValueError, match="world score"):
        world.to_dict()


@pytest.mark.parametrize("payload", [None, "safety", [{}], [False], [{"score_key": " ", "new_value": 40}]])
def test_legacy_drift_with_malformed_rows_cannot_reset_a_saved_value(payload):
    record = WorldEventRecord(kind="civilization_phase_drifted").to_dict()
    record["render_params"] = {"score_changes": payload}
    with pytest.raises(ValueError, match="world score"):
        WorldEventRecord.from_dict(record)
