from __future__ import annotations

import pytest

from fantasy_simulator.world_dynamics.rule_overrides import (
    clone_default_event_impact_rules,
    clone_default_propagation_rules,
    resolve_event_impact_rule_overrides,
    resolve_propagation_rule_overrides,
    validate_event_impact_rules,
    validate_propagation_rules,
)


def test_event_impact_rule_resolution_layers_partial_overrides_onto_defaults() -> None:
    resolved = resolve_event_impact_rule_overrides({"meeting": {"mood": 7}})

    assert resolved["meeting"]["mood"] == 7
    assert resolved["battle"]["danger"] == 3


def test_propagation_rule_resolution_layers_partial_overrides_onto_defaults() -> None:
    resolved = resolve_propagation_rule_overrides(
        {"road_damage_from_danger": {"danger_threshold": 101, "road_penalty": 0}}
    )

    assert resolved["road_damage_from_danger"]["danger_threshold"] == 101
    assert resolved["danger"]["cap"] == 15
    assert resolved["topology"]["mode"] == "travel"


def test_clone_default_rule_tables_are_defensive_copies() -> None:
    impact_rules = clone_default_event_impact_rules()
    propagation_rules = clone_default_propagation_rules()

    impact_rules["battle"]["danger"] = 99
    propagation_rules["danger"]["cap"] = 99

    fresh_impact_rules = clone_default_event_impact_rules()
    fresh_propagation_rules = clone_default_propagation_rules()
    assert fresh_impact_rules["battle"]["danger"] == 3
    assert fresh_propagation_rules["danger"]["cap"] == 15


def test_validate_event_impact_rules_rejects_unknown_attribute() -> None:
    rules = clone_default_event_impact_rules()
    rules["meeting"] = {"curiosity": 3}

    with pytest.raises(ValueError, match="Unsupported impact attribute"):
        validate_event_impact_rules(rules)


def test_validate_propagation_rules_rejects_missing_required_key() -> None:
    rules = clone_default_propagation_rules()
    del rules["danger"]["cap"]

    with pytest.raises(ValueError, match="missing key: cap"):
        validate_propagation_rules(rules)


def test_validate_propagation_rules_rejects_decay_outside_probability_range() -> None:
    rules = clone_default_propagation_rules()
    rules["danger"]["decay"] = 1.5

    with pytest.raises(ValueError, match="between 0 and 1"):
        validate_propagation_rules(rules)


def test_validate_propagation_rules_rejects_bool_for_numeric_fields() -> None:
    rules = clone_default_propagation_rules()
    rules["danger"]["decay"] = True

    with pytest.raises(ValueError, match="must be numeric"):
        validate_propagation_rules(rules)


def test_validate_propagation_rules_rejects_bool_for_int_fields() -> None:
    rules = clone_default_propagation_rules()
    rules["danger"]["cap"] = False

    with pytest.raises(ValueError, match="must be int"):
        validate_propagation_rules(rules)


def test_validate_propagation_rules_allows_disabled_road_damage_threshold_sentinel() -> None:
    rules = clone_default_propagation_rules()
    rules["road_damage_from_danger"]["danger_threshold"] = 101

    validate_propagation_rules(rules)


def test_validate_propagation_rules_rejects_negative_road_penalty() -> None:
    rules = clone_default_propagation_rules()
    rules["road_damage_from_danger"]["road_penalty"] = -1

    with pytest.raises(ValueError, match="must be >= 0"):
        validate_propagation_rules(rules)


def test_validate_propagation_rules_rejects_unknown_disable_sentinel() -> None:
    rules = clone_default_propagation_rules()
    rules["road_damage_from_danger"]["danger_threshold"] = 999

    with pytest.raises(ValueError, match="101 to disable"):
        validate_propagation_rules(rules)


def test_validate_propagation_rules_rejects_unknown_topology_mode() -> None:
    rules = clone_default_propagation_rules()
    rules["topology"]["mode"] = "telepathy"

    with pytest.raises(ValueError, match="must be one of"):
        validate_propagation_rules(rules)


def test_settings_and_recorder_use_the_same_bounds_and_impact_validation():
    from fantasy_simulator.world_core import indicators
    from fantasy_simulator.world_event import state as event_state
    from fantasy_simulator.world_location import state as location_state

    assert validate_event_impact_rules is indicators.validate_event_impact_rules
    assert event_state.validate_event_impact_rules is validate_event_impact_rules
    assert event_state.DEFAULT_EVENT_IMPACT_RULES is indicators.DEFAULT_EVENT_IMPACT_RULES
    assert resolve_event_impact_rule_overrides is indicators.resolve_event_impact_rule_overrides
    assert location_state.clamp_state is indicators.clamp_state
    assert location_state.clamp_reputation is indicators.clamp_reputation
    assert [indicators.clamp_state(n) for n in (-101, -1, 0, 27, 101)] == [0, 0, 0, 27, 100]
    assert [indicators.clamp_reputation(n) for n in (-101, -1, 0, 27, 101)] == [-100, -1, 0, 27, 100]
