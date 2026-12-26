"""Calendar advancement helpers for :class:`~.engine.Simulator`."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..world import World
    from ..world_event.models import WorldEventRecord

    class _ProgressionHost:
        world: World
        current_month: int
        current_day: int
        elapsed_days: int
        pending_notifications: list[WorldEventRecord]
        _favorites_worsened_this_year: set[str]
        _recently_completed_adventures: list[AdventureRun]

        def _run_day(self, month: int, day: int) -> None: ...
else:
    _ProgressionHost = object


class EngineProgressionMixin(_ProgressionHost):
    """Run and advance the world simulation clock."""

    def run(self, years: int = 10) -> None:
        """Simulate *years* years of in-world history."""
        self.advance_years(years)

    def advance_years(self, years: int = 1) -> None:
        """Advance by the requested number of full calendar years."""
        self.advance_days(years * self.world.days_per_year)

    def advance_months(self, months: int = 1) -> None:
        """Advance the simulation by *months* in-world months."""
        total_days = 0
        month_cursor = self.current_month
        day_cursor = self.current_day
        for _ in range(months):
            total_days += self.world.days_in_month(month_cursor) - day_cursor + 1
            month_cursor += 1
            if month_cursor > self.world.months_per_year:
                month_cursor = 1
            day_cursor = 1
        self.advance_days(total_days)

    def advance_days(self, days: int = 1) -> None:
        """Advance the simulation by *days* in-world days.

        This is the canonical progression path. Month and year helpers
        delegate here so that partial-month state is preserved naturally.
        """
        self._advance_window(days, pause_on_choice=False)

    def advance_until_decision(self, max_days: int) -> int:
        """Stop at a player decision, not at unrelated news. Return actual days."""
        if max_days <= 0 or self._has_decision():
            return 0
        return self._advance_window(max_days, pause_on_choice=True)

    def _has_decision(self) -> bool:
        return any(run.pending_choice is not None for run in self.world.active_adventures)

    def _advance_window(
        self, days: int, *, pause_on_choice: bool, after_day: Callable[[], bool] | None = None,
    ) -> int:
        self.pending_notifications.clear()
        start = self.elapsed_days
        for _ in range(days):
            if self.current_month == 1 and self.current_day == 1:
                self._reset_yearly_trackers()
            self._run_day(self.current_month, self.current_day)
            self.current_month, self.current_day, year_delta = self.world.advance_calendar_position(
                self.current_month,
                self.current_day,
                days=1,
            )
            self.elapsed_days += 1
            if year_delta:
                self.world.advance_time(year_delta)
            if (after_day and after_day()) or (pause_on_choice and self._has_decision()):
                break
        return self.elapsed_days - start

    def _reset_yearly_trackers(self) -> None:
        """Clear per-year transient state at a new in-world year boundary."""
        self._recently_completed_adventures.clear()
        self._favorites_worsened_this_year.clear()
