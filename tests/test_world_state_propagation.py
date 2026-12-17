from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from fantasy_simulator.world import World
from fantasy_simulator.world_state.propagation import (
    decay_toward_baseline,
    propagate_state_changes,
)


@dataclass
class _FakeLoc:
    id: str
    region_type: str = "plains"
    prosperity: int = 50
    danger: int = 0
    traffic: int = 0
    mood: int = 50
    safety: int = 50
    rumor_heat: int = 0
    road_condition: int = 80
    state_remainders: dict[str, float] = field(default_factory=dict)


def _clamp(value: int) -> int:
    return max(0, min(100, int(value)))


def test_decay_toward_baseline_moves_state_toward_defaults() -> None:
    world = World()
    loc = world.get_location_by_id("loc_thornwood")
    default_danger = world.location_state_defaults(loc.id, loc.region_type)["danger"]
    loc.danger = min(100, default_danger + 20)

    decay_toward_baseline(
        locations=world.grid.values(),
        months=12,
        months_per_year=world.months_per_year,
        state_decay_rate=0.30,
        location_defaults=world.location_state_defaults,
        clamp_state=_clamp,
    )

    assert loc.danger < default_danger + 20


def test_propagate_state_changes_spreads_high_danger_to_neighbors() -> None:
    world = World()
    source = world.get_location_by_id("loc_thornwood")
    neighbors = world.get_neighboring_locations(source.id)
    assert neighbors, "test requires at least one neighboring location"

    source.danger = 90
    for neighbor in neighbors:
        neighbor.danger = 10

    propagate_state_changes(
        locations=world.grid.values(),
        location_index=world._location_id_index,
        get_neighbors=world.get_neighboring_locations,
        months=12,
        months_per_year=world.months_per_year,
        clamp_state=_clamp,
    )

    assert any(neighbor.danger > 10 for neighbor in neighbors)


def test_threshold_below_min_source_does_not_propagate_danger_or_traffic() -> None:
    src = _FakeLoc(id="src", danger=39, traffic=34)
    n1 = _FakeLoc(id="n1", danger=0, traffic=0)
    index = {"src": src, "n1": n1}

    def _neighbors(_loc_id: str) -> list[_FakeLoc]:
        return [n1] if _loc_id == "src" else []

    propagate_state_changes(
        locations=[src, n1],
        location_index=index,
        get_neighbors=_neighbors,
        months=12,
        months_per_year=12,
        clamp_state=_clamp,
    )

    assert n1.danger == 0
    assert n1.traffic == 0


def test_small_months_still_apply_minimum_non_zero_change() -> None:
    src = _FakeLoc(id="src", danger=40)
    n1 = _FakeLoc(id="n1", danger=39)
    index = {"src": src, "n1": n1}

    def _neighbors(_loc_id: str) -> list[_FakeLoc]:
        return [n1] if _loc_id == "src" else []

    propagate_state_changes(
        locations=[src, n1],
        location_index=index,
        get_neighbors=_neighbors,
        months=1,
        months_per_year=12,
        clamp_state=_clamp,
    )

    assert n1.danger == 40


def test_road_condition_degrades_when_danger_threshold_crossed() -> None:
    src = _FakeLoc(id="src", danger=70, road_condition=80)
    n1 = _FakeLoc(id="n1")
    index = {"src": src, "n1": n1}

    def _neighbors(_loc_id: str) -> list[_FakeLoc]:
        return [n1] if _loc_id == "src" else []

    propagate_state_changes(
        locations=[src, n1],
        location_index=index,
        get_neighbors=_neighbors,
        months=12,
        months_per_year=12,
        clamp_state=_clamp,
    )

    assert src.road_condition == 72


def test_mood_from_ruin_is_capped_by_max_neighbors() -> None:
    src = _FakeLoc(id="src", prosperity=10)
    neighbors = [_FakeLoc(id=f"n{i}", mood=50) for i in range(6)]
    index = {"src": src, **{loc.id: loc for loc in neighbors}}

    def _neighbors(_loc_id: str) -> list[_FakeLoc]:
        return neighbors if _loc_id == "src" else []

    propagate_state_changes(
        locations=[src, *neighbors],
        location_index=index,
        get_neighbors=_neighbors,
        months=12,
        months_per_year=12,
        clamp_state=_clamp,
    )

    changed = [loc.id for loc in neighbors if loc.mood < 50]
    assert changed == ["n0", "n1", "n2", "n3"]


def test_mood_from_ruin_uses_stable_neighbor_order_before_capping() -> None:
    src = _FakeLoc(id="src", prosperity=10)
    neighbors_a = [_FakeLoc(id=f"n{i}", mood=50) for i in range(6)]
    neighbors_b = [_FakeLoc(id=loc.id, mood=50) for loc in reversed(neighbors_a)]

    def _run(neighbors: list[_FakeLoc]) -> list[str]:
        index = {"src": src, **{loc.id: loc for loc in neighbors}}

        def _neighbors(_loc_id: str) -> list[_FakeLoc]:
            return neighbors if _loc_id == "src" else []

        propagate_state_changes(
            locations=[src, *neighbors],
            location_index=index,
            get_neighbors=_neighbors,
            months=12,
            months_per_year=12,
            clamp_state=_clamp,
        )
        return sorted(loc.id for loc in neighbors if loc.mood < 50)

    assert _run(neighbors_a) == _run(neighbors_b) == ["n0", "n1", "n2", "n3"]


def test_propagation_rules_fail_fast_on_invalid_delta_type() -> None:
    src = _FakeLoc(id="src", danger=40)
    n1 = _FakeLoc(id="n1", danger=10)
    index = {"src": src, "n1": n1}

    def _neighbors(_loc_id: str) -> list[_FakeLoc]:
        return [n1] if _loc_id == "src" else []

    from fantasy_simulator.world_state import propagation as wsp

    custom_rules = wsp.clone_default_propagation_rules()
    custom_rules["danger"]["cap"] = "15"
    try:
        with pytest.raises(ValueError, match="must be int"):
            propagate_state_changes(
                locations=[src, n1],
                location_index=index,
                get_neighbors=_neighbors,
                months=12,
                months_per_year=12,
                clamp_state=_clamp,
                propagation_rules=custom_rules,
            )
    finally:
        custom_rules["danger"]["cap"] = 15


def test_pressure_is_limited_by_snapshot_not_number_or_order_of_sources() -> None:
    def run(order: list[str]) -> tuple[int, int]:
        target = _FakeLoc("target", danger=78, traffic=78)
        sources = [_FakeLoc(key, danger=80, traffic=80) for key in order]
        index = {loc.id: loc for loc in [target, *sources]}
        propagate_state_changes(
            locations=sources, location_index=index, get_neighbors=lambda _: [target],
            months=1, months_per_year=12, clamp_state=_clamp,
        )
        return target.danger, target.traffic

    single = run(["x"])
    assert single == run(["x", "y", "z"]) == run(["z", "y", "x"])
    assert all(78 < value <= 80 for value in single)


@pytest.mark.parametrize("months", [1, 3, 12])
def test_road_damage_is_annual_and_small_pressure_does_not_round_up_every_tick(months) -> None:
    src = _FakeLoc("source", danger=80, road_condition=80)
    target = _FakeLoc("target", danger=76)
    for _ in range(12 // months):
        propagate_state_changes(
            locations=[src], location_index={src.id: src, target.id: target},
            get_neighbors=lambda _: [target], months=months, months_per_year=12, clamp_state=_clamp,
        )
    assert src.road_condition == 72
    assert 76 < target.danger <= 78


def test_road_recovers_and_subpoint_pressure_survives_rebuilding_the_map() -> None:
    world = World()
    capital = world.get_location_by_id("loc_aethoria_capital")
    capital.road_condition = 0
    world.propagate_state(months=1)
    assert capital.road_condition > 0 and capital.state_remainders
    restored = World.from_dict(world.to_dict())
    for instance in (world, restored):
        for _ in range(17):
            instance.propagate_state(months=1)
    assert [loc.to_dict() for loc in world.grid.values()] == [loc.to_dict() for loc in restored.grid.values()]
    assert capital.road_condition > 20
