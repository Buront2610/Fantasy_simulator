"""Bounds and event deltas shared by location state, authored settings and the event recorder."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Mapping

_VALID_IMPACT_ATTRIBUTES = {
    "prosperity",
    "safety",
    "mood",
    "danger",
    "traffic",
    "rumor_heat",
    "road_condition",
}

DEFAULT_EVENT_IMPACT_RULES: Dict[str, Dict[str, int]] = {
    "death": {"safety": -3, "mood": -5, "rumor_heat": +10},
    "battle_fatal": {"safety": -5, "mood": -8, "danger": +5, "rumor_heat": +15},
    "battle": {"safety": -2, "mood": -3, "danger": +3, "rumor_heat": +5},
    "discovery": {"rumor_heat": +5, "traffic": +3},
    "marriage": {"mood": +3},
    "adventure_death": {"danger": +5, "mood": -5, "rumor_heat": +10},
    "adventure_discovery": {"rumor_heat": +5, "traffic": +2, "prosperity": +2},
    "adventure_started": {"traffic": +2},
    "adventure_returned": {"mood": +2, "traffic": +1},
    "journey": {"traffic": +1},
    "injury_recovery": {"mood": +1},
    "condition_worsened": {"mood": -2, "rumor_heat": +3},
    "dying_rescued": {"mood": +3, "rumor_heat": +5},
}


def clamp_state(value: int) -> int:
    return max(0, min(100, int(value)))


def clamp_reputation(value: int) -> int:
    return max(-100, min(100, int(value)))


def validate_event_impact_rules(rules: Mapping[str, Mapping[str, int]]) -> None:
    """Validate impact-rule schema (DbC fail-fast for configuration errors)."""
    for kind, deltas in rules.items():
        for attr, delta in deltas.items():
            if attr not in _VALID_IMPACT_ATTRIBUTES:
                raise ValueError(f"Unsupported impact attribute in EVENT_IMPACT_RULES[{kind!r}]: {attr}")
            if not isinstance(delta, int) or isinstance(delta, bool):
                raise ValueError(
                    f"Unsupported impact delta type in EVENT_IMPACT_RULES[{kind!r}][{attr!r}]: {type(delta)!r}"
                )


def clone_default_event_impact_rules() -> Dict[str, Dict[str, int]]:
    """Return a mutable deep copy of bundled default impact rules."""
    return deepcopy(DEFAULT_EVENT_IMPACT_RULES)


def resolve_event_impact_rule_overrides(
    overrides: Mapping[str, Mapping[str, Any]] | None,
) -> Dict[str, Dict[str, int]]:
    """Layer event impact overrides onto the canonical default table."""
    merged = clone_default_event_impact_rules()
    if overrides:
        for kind, deltas in overrides.items():
            if not isinstance(deltas, Mapping):
                raise ValueError(f"event_impact_rules[{kind!r}] must be an object")
            bucket = merged.setdefault(str(kind), {})
            for attr, delta in deltas.items():
                bucket[str(attr)] = delta
    validate_event_impact_rules(merged)
    return {
        kind: {attr: int(delta) for attr, delta in deltas.items()}
        for kind, deltas in merged.items()
    }
