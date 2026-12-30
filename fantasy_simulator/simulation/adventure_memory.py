"""Resolved-adventure world-memory helpers for the simulator."""

from __future__ import annotations

from typing import TYPE_CHECKING, List

from ..adventure import AdventureRun, generate_adventure_id
from ..adventure.cargo_model import CargoLoad
from ..adventure.roadwork import is_local_repair
from ..adventure.site_state import apply_adventure_site_state
from ..i18n import tr
from ..narrative.context import alias_for_event, build_narrative_context, derive_relation_hint, epitaph_for_character

if TYPE_CHECKING:
    from random import Random
    from ..character import Character
    from ..world import World


class AdventureMemoryMixin:
    """Mixin for recording traces, memorials, and aliases from adventures."""

    if TYPE_CHECKING:
        world: World
        id_rng: Random

        @staticmethod
        def _format_party_names_from_list(names: List[str], max_shown: int = 3) -> str: ...

    def _apply_world_memory(self, run: AdventureRun, *, fatal_leg_end: str | None = None) -> None:
        """Record live traces, memorials, and aliases from a resolved adventure."""
        itinerary = run.itinerary
        if itinerary is not None and run.outcome == "stranded":
            self.world.add_live_trace(itinerary.current_site_id, self.world.year, run.character_name,
                                      run.detail_log[-1])
            return
        if itinerary is not None and not itinerary.visited_destination and run.outcome != "death":
            return
        dest = itinerary.current_site_id if itinerary is not None and run.outcome == "death" else run.destination
        dest_name = self.world.location_name(dest)
        if fatal_leg_end:
            # Keep the memorial at the last confirmed stop, identify the actual leg in its dedication.
            dest_name = tr("death_route", origin=dest_name, destination=self.world.location_name(fatal_leg_end))

        trace_text = self._build_adventure_trace_text(run, dest_name)
        self.world.add_live_trace(dest, self.world.year, run.character_name, trace_text)
        apply_adventure_site_state(self.world, run)

        if run.outcome != "death":
            return
        self._record_adventure_death_memory(run, dest, dest_name)

    def _build_adventure_trace_text(self, run: AdventureRun, dest_name: str) -> str:
        """Return localized live-trace text for a resolved adventure."""
        if run.outcome == "death":
            deceased = self.world.get_character_by_id(run.death_member_id or run.character_id)
            return tr("live_trace_adventure_death", name=deceased.name if deceased else run.character_name,
                      destination=dest_name, year=self.world.year)
        if run.objective is not None and run.objective.purpose == "rescue":
            key = "live_trace_rescue_completed" if run.objective.status == "completed" else "live_trace_rescue_failed"
            return tr(key, name=run.character_name, destination=dest_name, year=self.world.year)
        if run.objective is not None and run.objective.purpose == "study":
            return self._study_trace(run, dest_name)
        if run.objective is not None and run.objective.cargo is not None:
            return self._cargo_trace(run, run.objective.cargo, dest_name)
        return self._exploration_trace(run, dest_name)

    def _study_trace(self, run: AdventureRun, dest_name: str) -> str:
        goal = run.objective
        if not goal:
            raise ValueError("Missing study objective")
        success = goal.status == "completed"
        if goal.study_volume:
            key = "chronicle.trip_success" if run.outcome == "safe_return" and success else "chronicle.trip_failed"
        elif goal.study_estate:
            key = "estate.trace" if success else "estate.failed"
        elif success:
            key = "study.trace" if goal.study_root else "study.revisit_trace"
        else:
            key = "study.failed"
        return tr(key, name=run.character_name, destination=dest_name, year=self.world.year)

    def _cargo_trace(self, run: AdventureRun, cargo: CargoLoad, dest_name: str) -> str:
        if cargo.repair is not None and cargo.state == "delivered":
            return tr("repair.trace", year=self.world.year, name=run.character_name, destination=dest_name,
                      other=self.world.location_name(cargo.repair.other_end))
        key = "repair.local_trace" if is_local_repair(run) else "cargo.trace"
        return tr(key, name=run.character_name, destination=dest_name,
                  state=tr(f"cargo.state_{cargo.state}"), year=self.world.year)

    def _exploration_trace(self, run: AdventureRun, dest_name: str) -> str:
        if run.is_party:
            members = [self.world.get_character_by_id(mid) for mid in run.member_ids]
            names = [m.name for m in members if m is not None]
            if not names:
                names = [run.character_name]
            party_str = self._format_party_names_from_list(names)
            if run.outcome == "retreat":
                trace_key = "live_trace_party_retreat"
            elif run.outcome == "injury":
                trace_key = "live_trace_party_injury"
            else:
                trace_key = "live_trace_party_safe"
            return tr(trace_key, party=party_str, destination=dest_name, year=self.world.year)

        if run.outcome == "retreat":
            trace_key = "live_trace_solo_retreat"
        elif run.outcome == "injury":
            trace_key = "live_trace_solo_injury"
        else:
            trace_key = "live_trace_solo_safe"
        return tr(trace_key, name=run.character_name, destination=dest_name, year=self.world.year)

    def _record_adventure_death_memory(self, run: AdventureRun, dest: str, dest_name: str) -> None:
        """Create memorial and alias records for an adventure death."""
        memorial_template_history = getattr(self, "memorial_template_history", None)
        alias_template_history = getattr(self, "alias_template_history", None)
        deceased_id = run.death_member_id or run.character_id
        char = self.world.get_character_by_id(deceased_id)
        char_name = char.name if char is not None else run.character_name
        observers = self._surviving_observers_for_deceased(run, deceased_id)
        context = build_narrative_context(
            self.world,
            dest,
            self.world.year,
            observer=observers,
            subject_id=deceased_id,
        )
        relation_hint = derive_relation_hint(observers, deceased_id)
        epitaph = epitaph_for_character(
            char_name,
            self.world.year,
            dest_name,
            "adventure_death",
            char=char,
            template_history=memorial_template_history,
            relation_hint=relation_hint,
            context=context,
        )
        memorial_id = generate_adventure_id(self.id_rng)
        self.world.add_memorial(
            memorial_id,
            deceased_id,
            char_name,
            dest,
            self.world.year,
            "adventure_death",
            epitaph,
        )
        dest_loc = self.world.get_location_by_id(dest)
        if dest_loc is None:
            return
        alias = alias_for_event(
            "adventure_death",
            char_name,
            dest_name,
            template_history=alias_template_history,
            relation_hint=relation_hint,
            context=context,
        )
        self.world.add_alias(dest, alias)

    def _surviving_observers_for_deceased(
        self,
        run: AdventureRun,
        deceased_id: str,
    ) -> List["Character"]:
        """Return living party observers for directional relation lookup."""
        if not getattr(run, "is_party", False):
            return []
        observers: List["Character"] = []
        for member_id in getattr(run, "member_ids", []):
            if member_id == deceased_id:
                continue
            observer = self.world.get_character_by_id(member_id)
            if observer is not None and observer.alive:
                observers.append(observer)
        return observers
