"""Shared rate helpers for simulation time progression."""

from __future__ import annotations

from ..world_calendar.rates import annual_probability_to_fraction

__all__ = ["annual_probability_to_fraction", "distributed_budget"]

_FLOAT_EPS = 1e-9


def distributed_budget(total_per_year: float, periods_per_year: int, rng) -> int:
    """Distribute an annual integer-ish budget across equal periods stochastically."""
    if periods_per_year <= 0:
        return 0
    total = max(0.0, total_per_year)
    base = int(total / periods_per_year)
    remainder = total / periods_per_year - base
    extra = 1 if (remainder > _FLOAT_EPS and rng.random() < remainder) else 0
    return base + extra
