"""Location-state decay/propagation helpers for ``World``.

TD-3 split: isolate state propagation mechanics from world orchestration.
"""

from __future__ import annotations

from math import ceil
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Protocol, Tuple

from ..world_dynamics.rule_overrides import (
    DEFAULT_PROPAGATION_RULES,
    clone_default_propagation_rules as _clone_default_propagation_rules,
    is_disabled_threshold,
    validate_propagation_rules,
)


class SupportsPropagationLocation(Protocol):
    id: str
    region_type: str
    prosperity: int
    danger: int
    traffic: int
    mood: int
    safety: int
    rumor_heat: int
    road_condition: int
    state_remainders: Dict[str, float]


def _quantize(loc: SupportsPropagationLocation, key: str, amount: float, *, front_load: bool = False) -> int:
    """Carry the signed sub-point remainder, independently per process.

    The first incoming positive signal is visible immediately. It borrows
    against the *next* ticks, unlike a mandatory +/-1 on every update.
    """
    offsets = loc.state_remainders
    total = round(amount + offsets.get(key, 0.0), 10)
    points = ceil(total) if front_load else round(total)
    remainder = round(total - points, 10)
    if remainder:
        offsets[key] = remainder
    else:
        offsets.pop(key, None)
    return points


def decay_toward_baseline(
    *,
    locations: Iterable[SupportsPropagationLocation],
    months: int,
    months_per_year: int,
    state_decay_rate: float,
    location_defaults: Callable[[str, str], Dict[str, int]],
    clamp_state: Callable[[int], int],
) -> None:
    """Pull volatile state fields toward region defaults."""
    period_months = max(1, months)
    decay_rate = 1.0 - ((1.0 - state_decay_rate) ** (period_months / months_per_year))

    for loc in locations:
        defaults = location_defaults(loc.id, loc.region_type)
        for attr in ("danger", "traffic", "mood", "safety", "rumor_heat", "road_condition"):
            current = getattr(loc, attr)
            baseline = defaults[attr]
            diff = baseline - current
            key = f"decay:{attr}"
            if diff == 0 or not decay_rate:
                loc.state_remainders.pop(key, None)
                continue
            adjustment = _quantize(loc, key, diff * decay_rate)
            if abs(adjustment) >= abs(diff):
                adjustment = diff
                loc.state_remainders.pop(key, None)
            setattr(loc, attr, clamp_state(current + adjustment))


def propagate_state_changes(
    *,
    locations: Iterable[SupportsPropagationLocation],
    location_index: Mapping[str, SupportsPropagationLocation],
    get_neighbors: Callable[[str], List[SupportsPropagationLocation]],
    months: int,
    months_per_year: int,
    clamp_state: Callable[[int], int],
    propagation_rules: Optional[Mapping[str, Mapping[str, Any]]] = None,
) -> None:
    """Propagate danger/traffic/mood/road-condition across neighboring locations."""
    rules = DEFAULT_PROPAGATION_RULES if propagation_rules is None else propagation_rules
    validate_propagation_rules(rules)
    period_months = max(1, months)
    period_fraction = period_months / months_per_year

    # One snapshot, one pressure per destination. A dense road network must
    # not multiply the configured annual cap, nor push past the strongest
    # source. A small gradient should exert less pressure than a large one.
    pressures: Dict[Tuple[str, str], int] = {}
    penalties: Dict[Tuple[str, str], int] = {}
    for loc in locations:
        neighbors = get_neighbors(loc.id)
        for attr in ("danger", "traffic"):
            source = getattr(loc, attr)
            if source < rules[attr]["min_source"]:
                continue
            for neighbor in neighbors:
                gap = source - getattr(neighbor, attr)
                key = (neighbor.id, attr)
                if gap > pressures.get(key, 0):
                    pressures[key] = gap

        rule = rules["mood_from_ruin"]
        if loc.prosperity < rule["source_threshold"]:
            for neighbor in sorted(neighbors, key=lambda item: item.id)[:rule["max_neighbors"]]:
                key = (neighbor.id, "mood")
                penalties[key] = penalties.get(key, 0) + rule["neighbor_penalty"]

        rule = rules["road_damage_from_danger"]
        if not is_disabled_threshold(rule["danger_threshold"]) and loc.danger >= rule["danger_threshold"]:
            penalties[(loc.id, "road_condition")] = rule["road_penalty"]

    for (loc_id, attr), gap in pressures.items():
        target = location_index.get(loc_id)
        if target is not None:
            rule = rules[attr]
            rate = min(gap * rule["decay"], rule["cap"])
            delta = _quantize(target, f"spread:{attr}", rate * period_fraction, front_load=True)
            setattr(target, attr, clamp_state(getattr(target, attr) + min(gap, delta)))
    for (loc_id, attr), penalty in penalties.items():
        target = location_index.get(loc_id)
        if target is not None:
            delta = _quantize(target, f"penalty:{attr}", -penalty * period_fraction)
            setattr(target, attr, clamp_state(getattr(target, attr) + delta))


def clone_default_propagation_rules() -> Dict[str, Dict[str, Any]]:
    """Compatibility wrapper around the shared rule-table owner."""
    return _clone_default_propagation_rules()
