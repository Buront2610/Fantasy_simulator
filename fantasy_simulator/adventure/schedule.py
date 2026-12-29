"""Persisted per-adventure timing and supplies, measured in simulation days."""

from dataclasses import asdict, dataclass
from math import ceil


PACE_DURATION = {"standard": 1.0, "cautious": 1.5, "swift": 0.75}
PACE_RISK = {"standard": 1.0, "cautious": 0.70, "swift": 1.20}
PACE_DISCOVERY = {"standard": 1.0, "cautious": 1.10, "swift": 0.90}

DEFAULT_ROUTE_DAYS = 7
MAX_SURVEY_DAYS = 30
MAX_RESCUE_DAYS = 7


def work_duration(interval: int, mode: str) -> int:
    return max(1, ceil(interval * PACE_DURATION[mode]))


def mission_intervals(purpose: str, step_days: int, route_days: int | None) -> tuple[int, int]:
    """Days per route cost unit and per task. Preserve accelerated simulation settings."""
    travel = min(step_days, DEFAULT_ROUTE_DAYS) if route_days is None else route_days
    if purpose in ("transport", "study"):
        return travel, 1
    return travel, min(step_days, MAX_RESCUE_DAYS if purpose == "rescue" else MAX_SURVEY_DAYS)


@dataclass
class AdventureSchedule:
    next_step_tick: int
    last_tick: int
    interval_days: int
    deadline_tick: int
    provisions: int
    initial_provisions: int
    segment_mode: str = "standard"
    travel_days_per_cost: int | None = None

    def __post_init__(self) -> None:
        for name in ("next_step_tick", "last_tick", "interval_days", "deadline_tick",
                     "provisions", "initial_provisions"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer")
        if self.interval_days < 1 or self.initial_provisions < 1:
            raise ValueError("Adventure duration and initial provisions must be positive")
        if self.next_step_tick < self.last_tick or self.provisions > self.initial_provisions:
            raise ValueError("Inconsistent adventure schedule")
        if self.segment_mode not in PACE_DURATION:
            raise ValueError("Unknown adventure segment mode")
        travel = self.travel_days_per_cost
        if travel is not None and (type(travel) is not int or travel < 1):
            raise ValueError("travel_days_per_cost must be a positive integer")

    @property
    def route_days(self) -> int:
        # Earlier schedules used the task interval on every leg, including the return.
        return self.interval_days if self.travel_days_per_cost is None else self.travel_days_per_cost

    @classmethod
    def begin(cls, tick: int, interval: int, members: int, *, route_days: int | None = None) -> "AdventureSchedule":
        provisions = interval * 6 * members
        if type(route_days) is int and route_days == interval:
            route_days = None
        return cls(tick + interval, tick, interval, tick + interval * 6, provisions, provisions,
                   travel_days_per_cost=route_days)

    def remaining_provisions(self, tick: int, members: int) -> int:
        return max(0, self.provisions - max(0, tick - self.last_tick) * members)

    def supply_state_at(self, tick: int, members: int) -> str:
        ratio = self.remaining_provisions(tick, members) / self.initial_provisions
        return "critical" if ratio <= 0.2 else "low" if ratio <= 0.5 else "full"

    def limit_at(self, tick: int, members: int) -> str | None:
        if tick >= self.deadline_tick:
            return "deadline"
        return "supplies" if self.remaining_provisions(tick, members) == 0 else None

    def settle(self, tick: int, members: int) -> None:
        if tick < self.last_tick:
            raise ValueError("Adventure clock cannot move backwards")
        self.provisions = self.remaining_provisions(tick, members)
        self.last_tick = tick

    def plan_next(self, state: str, tick: int, *, search_saved: int = 0) -> None:
        duration = 1 if state == "waiting_for_choice" else self.interval_days
        if state == "exploring":
            duration = max(1, work_duration(duration, self.segment_mode) - search_saved)
        self.next_step_tick = tick + duration
        if state not in ("returning", "resolved"):
            self.next_step_tick = min(self.next_step_tick, max(tick + 1, self.deadline_tick))

    def to_dict(self) -> dict:
        result = asdict(self)
        if self.travel_days_per_cost is None:
            result.pop("travel_days_per_cost")
        return result

    @classmethod
    def from_dict(cls, data: dict) -> "AdventureSchedule":
        return cls(**data)
