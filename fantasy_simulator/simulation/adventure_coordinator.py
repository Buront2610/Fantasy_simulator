"""Adventure lifecycle management for the Simulator.

This module keeps the active adventure progression loop and composes helper
mixins for launch, memory, and query responsibilities.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from ..adventure import AdventureRun, AdventureStepResult, select_party_policy
from ..world_language.innovations import apply_innovations
from .adventure_memory import AdventureMemoryMixin
from .adventure_partying import AdventureStartMixin
from .adventure_queries import AdventureQueryMixin
from .adventure_transition import apply_adventure_transition
from .adventure_travel import defer_disconnected_return

if TYPE_CHECKING:
    from ..events import EventSystem

__all__ = ["AdventureMixin", "select_party_policy"]


class AdventureMixin(
    AdventureStartMixin,
    AdventureMemoryMixin,
    AdventureQueryMixin,
):
    """Mixin providing adventure management methods for the Simulator.

    Expected attributes on *self* (provided by ``engine.Simulator``):
    - ``world``: the World instance
    - ``current_month``: current in-world month (1–12)
    - ``adventure_steps_per_year``: steps to advance per year
    - ``event_system``: EventSystem instance
    - ``rng``, ``id_rng``: RNG instances
    - ``_recently_completed_adventures``: list of recently completed runs
    """

    if TYPE_CHECKING:
        event_system: EventSystem
        _recently_completed_adventures: list[AdventureRun]

        def _adventure_steps_for_day(self) -> int: ...

    def _advance_adventures(self, steps: Optional[int] = None) -> None:
        """Advance active adventures by a configurable number of internal steps."""
        paused_until_next_year = set()
        step_budget = self.adventure_steps_per_year if steps is None else max(0, steps)
        for _ in range(step_budget):
            active_ids = [run.adventure_id for run in self.world.active_adventures]
            for adventure_id in active_ids:
                if adventure_id in paused_until_next_year:
                    continue
                run = self.world.get_adventure_by_id(adventure_id)
                if run is None or run.is_resolved or run.schedule is not None:
                    continue
                had_pending_choice = run.pending_choice is not None
                apply_adventure_transition(self, run)
                if not run.is_resolved and not had_pending_choice and run.pending_choice is not None:
                    paused_until_next_year.add(run.adventure_id)

    def _run_adventure_progression(self) -> None:
        self._advance_scheduled_adventures()
        if any(run.schedule is None for run in self.world.active_adventures):
            steps = self._adventure_steps_for_day()
            if steps > 0:
                self._advance_adventures(steps=steps)

    def _advance_scheduled_adventures(self) -> None:
        """Process each due operation once; waiting runs consume no progression RNG."""
        if self.adventure_steps_per_year <= 0:
            return
        tick = self.elapsed_days + 1
        for run in list(self.world.active_adventures):
            if run.schedule is not None and not run.is_resolved and run.schedule.next_step_tick <= tick:
                if defer_disconnected_return(self.world, run, tick):
                    continue
                apply_adventure_transition(self, run)

    def _record_adventure_step_result(self, run: AdventureRun, result: AdventureStepResult) -> str | None:
        """Store facts as emitted; translated prose never determines their kind."""
        if result.adventure_id != run.adventure_id:
            raise ValueError("Adventure result belongs to another run")
        choice_record_id = None
        for fact in result.facts:
            record = self._record_world_event(
                fact.description, kind=fact.kind, location_id=fact.location_id,
                primary_actor_id=fact.primary_actor_id, secondary_actor_ids=list(fact.secondary_actor_ids),
                cause_event_ids=list(fact.cause_event_ids), severity=fact.severity,
                summary_key=fact.summary_key, render_params=fact.render_params,
            )
            self.world.assets.bind_event(fact.render_params.get("asset_operations", []), record.record_id)
            run.related_event_ids.append(record.record_id)
            if fact.kind == "adventure_medicine_given":
                # Both accounts retain the older forms. Only the bound receipt can transmit a word.
                apply_innovations(self.world, record, "")
            if fact.kind == "adventure_choice":
                choice_record_id = record.record_id
        return choice_record_id

    def _complete_resolved_adventure(self, run: AdventureRun) -> None:
        """Apply side effects and move a resolved adventure into completed storage."""
        if run.outcome == "death":
            deceased = self.world.get_character_by_id(run.death_member_id or run.character_id)
            if deceased is not None and not deceased.alive:
                self.event_system.handle_death_side_effects(deceased, self.world)
        self._apply_world_memory(run)
        self._recently_completed_adventures.append(run)
        self.world.complete_adventure(run.adventure_id)
