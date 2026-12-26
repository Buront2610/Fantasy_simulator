"""Memory and dynamic-location methods for :class:`fantasy_simulator.world.World`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Container, Dict, Iterable, List, Optional, Tuple

from ..world_event.api import WorldChangeRecording, WorldEventRecorderPort
from ..world_event.models import WorldEventRecord
from ..world_event.rendering import render_event_record
from ..world_event.state import apply_event_impact_to_location
from ..world_core.indicators import clamp_state
from ..world_core.ids import EventRecordId, FactionId, LocationId, RouteId
from ..world_dynamics import pressure as world_conflict_pressure
from ..world_arc import management as world_arcs
from ..world_change import (
    DeclareWarCommand,
    EndWarCommand,
    MutateTerrainCellCommand,
    RenameLocationCommand,
    SetLocationControllingFactionCommand,
    SetRouteBlockedCommand,
    apply_world_change_set,
    build_war_ended_change_set,
    build_war_declaration_change_set,
    build_location_occupation_change_set,
    build_location_rename_change_set,
    build_route_blocked_change_set,
    build_terrain_cell_mutation_change_set,
)
from ..world_dynamics.changes import (
    apply_controlling_faction,
    apply_location_rename,
    apply_route_blocked_state,
)
from ..world_location.state import LocationState
from ..world_location.lookup_api import WorldLocationLookupMixin
from . import (
    add_alias as add_location_alias,
    add_live_trace as add_location_live_trace,
    link_memorial_record,
    memorials_for_location,
)
from ..world_core.records import MemorialRecord

if TYPE_CHECKING:
    from ..content.setting_bundle import SettingBundle

__all__ = ["WorldConflictMixin", "WorldLocationLookupMixin", "WorldMemoryMixin"]


def _render_world_change_description(
    *,
    summary_key: str,
    render_params: Dict[str, Any],
    fallback_description: str,
    world_context: Any = None,
) -> str:
    record = WorldEventRecord(
        description=fallback_description,
        summary_key=summary_key,
        render_params=render_params,
    )
    try:
        description = render_event_record(record, world=world_context)
    except TypeError:
        description = render_event_record(record)
    if not description:
        raise ValueError("world-change event description must not be empty")
    return description


def _apply_caused_language_evolution(world: Any, record: WorldEventRecord, cause_key: str) -> None:
    apply_language_evolution = getattr(world, "apply_language_evolution_from_event", None)
    if callable(apply_language_evolution):
        apply_language_evolution(record, cause_key=cause_key)


class WorldConflictMixin:
    """Headless PR-K conflict/war API methods."""

    if TYPE_CHECKING:
        year: int
        routes: Any
        MAX_LIVE_TRACES: int
        _location_id_index: Dict[str, LocationState]

        _setting_bundle: SettingBundle

        def _world_change_description(
            self,
            *,
            summary_key: str,
            render_params: Dict[str, Any],
            fallback_description: str,
        ) -> str: ...

        @property
        def location_ids(self) -> List[str]: ...

        def world_change_event_recorder(
            self, recording: WorldChangeRecording | None = None,
        ) -> WorldEventRecorderPort: ...

    def _faction_aliases(self) -> dict[str, str]:
        entries = self._setting_bundle.world_definition.faction_entries()
        return {name: entry.key for entry in entries for name in (entry.key, entry.display_name) if name}

    def _war_factions(
        self, first: str, second: str, allowed: Container[str] | None, *, ending: bool,
    ) -> tuple[str, str, Container[str]]:
        """Keep the declaration's actual IDs when a later command uses the other spelling."""
        aliases = self._faction_aliases()
        if not isinstance(first, str) or not isinstance(second, str):
            raise ValueError("war requires two faction IDs")
        first, second = first.strip(), second.strip()
        a, b = aliases.get(first, first), aliases.get(second, second)
        known = aliases.keys() if allowed is None else allowed
        if (not ending or allowed is not None) and (first not in known or second not in known):
            # The command validator reports unknown IDs against the caller's explicit list.
            return first, second, known
        if ending:
            # v9 allowed simultaneous spellings of a pair, even a key against its own display name.
            # Close the exact legacy declaration first. Never create a new self-war.
            exact = world_arcs.find_active_war_arc(self, first, second)
            if exact is not None:
                return first, second, exact.participant_faction_ids
        if a and a == b:
            raise ValueError("war requires two distinct factions")
        for arc in world_arcs.active_world_arcs(self, kind="war"):
            participants = {aliases.get(name, name): name for name in arc.participant_faction_ids}
            if a in participants and b in participants:
                # A declared war can finish even when its participants came from an external list.
                return participants[a], participants[b], arc.participant_faction_ids
        return first, second, known

    def apply_war_declaration(
        self,
        aggressor_faction_id: str,
        target_faction_id: str,
        *,
        location_ids: Iterable[str] = (),
        year: Optional[int] = None,
        month: int = 1,
        day: int = 1,
        calendar_key: str = "",
        recording: WorldChangeRecording | None = None,
        cause_key: str = "",
        cause_event_id: Optional[str] = None,
        known_faction_ids: Optional[Container[str]] = None,
    ) -> WorldEventRecord:
        """Record a headless faction war declaration as a canonical world-change event."""
        aggressor_faction_id, target_faction_id, known = self._war_factions(
            aggressor_faction_id, target_faction_id, known_faction_ids, ending=False,
        )
        command = DeclareWarCommand(
            aggressor_faction_id=FactionId(aggressor_faction_id),
            target_faction_id=FactionId(target_faction_id),
            location_ids=tuple(LocationId(location_id) for location_id in location_ids),
            year=self.year if year is None else year,
            month=month,
            day=day,
            calendar_key=calendar_key,
            cause_key=cause_key,
            cause_event_id=None if cause_event_id is None else EventRecordId(cause_event_id),
        )

        def _describe(summary_key: str, render_params: Dict[str, Any], fallback_description: str) -> str:
            return self._world_change_description(
                summary_key=summary_key,
                render_params=render_params,
                fallback_description=fallback_description,
            )

        change_set = build_war_declaration_change_set(
            command,
            known_faction_ids=known,
            location_ids=set(self.location_ids),
            describe=_describe,
        )
        stored_records = apply_world_change_set(
            change_set,
            routes=self.routes,
            record_event=self.world_change_event_recorder(recording),
        )
        record = stored_records[0]
        world_conflict_pressure.apply_war_pressure_to_locations(
            record,
            location_index=self._location_id_index,
            max_live_traces=self.MAX_LIVE_TRACES,
            world_context=self,
        )
        _apply_caused_language_evolution(self, record, cause_key or "war_declared")
        world_arcs.create_war_arc_from_record(self, record)
        return record

    def apply_war_ended(
        self,
        aggressor_faction_id: str,
        target_faction_id: str,
        *,
        location_ids: Iterable[str] = (),
        year: Optional[int] = None,
        month: int = 1,
        day: int = 1,
        calendar_key: str = "",
        recording: WorldChangeRecording | None = None,
        cause_key: str = "",
        cause_event_id: Optional[str] = None,
        known_faction_ids: Optional[Container[str]] = None,
    ) -> WorldEventRecord:
        """Record a headless faction war ending as a canonical world-change event."""
        aggressor_faction_id, target_faction_id, known = self._war_factions(
            aggressor_faction_id, target_faction_id, known_faction_ids, ending=True,
        )
        command = EndWarCommand(
            aggressor_faction_id=FactionId(aggressor_faction_id),
            target_faction_id=FactionId(target_faction_id),
            location_ids=tuple(LocationId(location_id) for location_id in location_ids),
            year=self.year if year is None else year,
            month=month,
            day=day,
            calendar_key=calendar_key,
            cause_key=cause_key,
            cause_event_id=None if cause_event_id is None else EventRecordId(cause_event_id),
        )

        def _describe(summary_key: str, render_params: Dict[str, Any], fallback_description: str) -> str:
            return self._world_change_description(
                summary_key=summary_key,
                render_params=render_params,
                fallback_description=fallback_description,
            )

        change_set = build_war_ended_change_set(
            command,
            known_faction_ids=known,
            location_ids=set(self.location_ids),
            describe=_describe,
        )
        stored_records = apply_world_change_set(
            change_set,
            routes=self.routes,
            record_event=self.world_change_event_recorder(recording),
        )
        record = stored_records[0]
        world_conflict_pressure.apply_war_pressure_to_locations(
            record,
            location_index=self._location_id_index,
            max_live_traces=self.MAX_LIVE_TRACES,
            world_context=self,
        )
        _apply_caused_language_evolution(self, record, cause_key or "war_ended")
        world_arcs.close_war_arc_from_record(self, record)
        return record


class WorldMemoryMixin:
    #: Maximum live traces kept per location (rolling window)
    MAX_LIVE_TRACES = 10
    #: Maximum aliases allowed per location
    MAX_ALIASES = 3

    if TYPE_CHECKING:
        year: int
        grid: Dict[Tuple[int, int], LocationState]
        routes: Any
        terrain_map: Any
        memorials: Dict[str, MemorialRecord]
        event_impact_rules: Dict[str, Dict[str, int]]
        _location_id_index: Dict[str, LocationState]
        _location_name_index: Dict[str, LocationState]

        def _faction_aliases(self) -> dict[str, str]: ...
        def get_travel_neighboring_locations(self, location_id: str) -> List[LocationState]: ...
        def record_event(self, record: WorldEventRecord) -> WorldEventRecord: ...

        def world_change_event_recorder(
            self, recording: WorldChangeRecording | None = None,
        ) -> WorldEventRecorderPort: ...

    def _route_location_name(self, location_id: str) -> str:
        location = self._location_id_index.get(location_id)
        if location is None:
            return location_id
        return location.canonical_name

    def _world_change_description(
        self,
        *,
        summary_key: str,
        render_params: Dict[str, Any],
        fallback_description: str,
    ) -> str:
        """Render a world-change description with a non-empty compatibility fallback."""
        return _render_world_change_description(
            summary_key=summary_key,
            render_params=render_params,
            fallback_description=fallback_description,
            world_context=self,
        )

    def _restore_location_rename_state(
        self,
        location_id: str,
        *,
        canonical_name: str,
        aliases: List[str],
    ) -> None:
        location = self._location_id_index[location_id]
        self._location_name_index.pop(location.canonical_name, None)
        location.canonical_name = canonical_name
        location.aliases = list(aliases)
        self._location_name_index[canonical_name] = location

    def apply_event_impact(self, kind: str, location_id: Optional[str]) -> List[Dict[str, Any]]:
        """Update location state quantities based on an event kind (design §5.5).

        Returns a list of impact dicts recording the state changes applied,
        each containing ``target_type``, ``target_id``, ``attribute``,
        ``old_value``, ``new_value``, and ``delta``.
        """
        return apply_event_impact_to_location(
            kind=kind,
            location_id=location_id,
            location_index=self._location_id_index,
            clamp_state=clamp_state,
            impact_rules=self.event_impact_rules,
        )

    def add_live_trace(
        self,
        location_id: str,
        year: int,
        char_name: str,
        text: str,
    ) -> None:
        """Record a visitor trace at a location (design §E-2)."""
        add_location_live_trace(
            location_index=self._location_id_index,
            location_id=location_id,
            year=year,
            char_name=char_name,
            text=text,
            max_live_traces=self.MAX_LIVE_TRACES,
        )

    def add_memorial(
        self,
        memorial_id: str,
        character_id: str,
        character_name: str,
        location_id: str,
        year: int,
        cause: str,
        epitaph: str,
    ) -> None:
        """Create a permanent memorial at a location (design §E-2)."""
        record = MemorialRecord(
            memorial_id=memorial_id,
            character_id=character_id,
            character_name=character_name,
            location_id=location_id,
            year=year,
            cause=cause,
            epitaph=epitaph,
        )
        link_memorial_record(
            memorials=self.memorials,
            location_index=self._location_id_index,
            record=record,
        )

    def add_alias(self, location_id: str, alias: str) -> None:
        """Append an alias to a location if not already present (design §E-2)."""
        add_location_alias(
            location_index=self._location_id_index,
            location_id=location_id,
            alias=alias,
            max_aliases=self.MAX_ALIASES,
        )

    def rename_location(self, location_id: str, new_name: str) -> str:
        """Legacy mutation helper; prefer ``apply_location_rename_change`` for canonical history."""
        location = self._location_id_index[location_id]
        normalized_name = new_name.strip()
        existing = self._location_name_index.get(normalized_name)
        if existing is not None and existing is not location:
            raise ValueError(f"location name already exists: {normalized_name}")
        old_name = apply_location_rename(
            self._location_id_index,
            location_id=location_id,
            new_name=new_name,
            max_aliases=self.MAX_ALIASES,
        )
        if old_name != location.canonical_name:
            self._location_name_index.pop(old_name, None)
            self._location_name_index[location.canonical_name] = location
        return old_name

    def apply_location_rename_change(
        self,
        location_id: str,
        new_name: str,
        *,
        year: Optional[int] = None,
        month: int = 1,
        day: int = 1,
        calendar_key: str = "",
        recording: WorldChangeRecording | None = None,
        cause_event_id: Optional[str] = None,
    ) -> WorldEventRecord | None:
        """Rename a location and record the canonical world-change event."""
        command = RenameLocationCommand(
            location_id=LocationId(location_id),
            new_name=new_name,
            year=self.year if year is None else year,
            month=month,
            day=day,
            calendar_key=calendar_key,
            cause_event_id=None if cause_event_id is None else EventRecordId(cause_event_id),
        )

        def _describe(summary_key: str, render_params: Dict[str, Any], fallback_description: str) -> str:
            return self._world_change_description(
                summary_key=summary_key,
                render_params=render_params,
                fallback_description=fallback_description,
            )

        change_set = build_location_rename_change_set(
            command,
            location_index=self._location_id_index,
            location_name_index=self._location_name_index,
            max_aliases=self.MAX_ALIASES,
            describe=_describe,
        )
        if change_set is None:
            return None
        stored_records = apply_world_change_set(
            change_set,
            routes=self.routes,
            record_event=self.world_change_event_recorder(recording),
            location_index=self._location_id_index,
            location_name_index=self._location_name_index,
        )
        if not stored_records:
            return None
        record = stored_records[0]
        world_conflict_pressure.apply_rename_pressure_to_location(
            record,
            location_index=self._location_id_index,
            max_live_traces=self.MAX_LIVE_TRACES,
            world_context=self,
        )
        _apply_caused_language_evolution(self, record, "location_renamed")
        return record

    def set_location_controlling_faction(self, location_id: str, faction_id: Optional[str]) -> Optional[str]:
        """Legacy mutation helper; prefer ``apply_controlling_faction_change`` for canonical history."""
        return apply_controlling_faction(
            self._location_id_index,
            location_id=location_id,
            faction_id=faction_id,
        )

    def apply_controlling_faction_change(
        self,
        location_id: str,
        faction_id: Optional[str],
        *,
        year: Optional[int] = None,
        month: int = 1,
        day: int = 1,
        calendar_key: str = "",
        recording: WorldChangeRecording | None = None,
        known_faction_ids: Optional[Container[str]] = None,
        allow_unknown_faction: bool = False,
        cause_event_id: Optional[str] = None,
    ) -> WorldEventRecord | None:
        """Set a location's controlling faction and record the canonical world-change event."""
        command = SetLocationControllingFactionCommand(
            location_id=LocationId(location_id),
            faction_id=None if faction_id is None else FactionId(faction_id),
            year=self.year if year is None else year,
            month=month,
            day=day,
            calendar_key=calendar_key,
            cause_event_id=None if cause_event_id is None else EventRecordId(cause_event_id),
        )

        def _describe(summary_key: str, render_params: Dict[str, Any], fallback_description: str) -> str:
            return self._world_change_description(
                summary_key=summary_key,
                render_params=render_params,
                fallback_description=fallback_description,
            )

        resolved_known_faction_ids = (
            None
            if allow_unknown_faction
            else known_faction_ids if known_faction_ids is not None else self._faction_aliases().keys()
        )
        change_set = build_location_occupation_change_set(
            command,
            location_index=self._location_id_index,
            location_name=self._route_location_name,
            known_faction_ids=resolved_known_faction_ids,
            describe=_describe,
        )
        if change_set is None:
            return None
        stored_records = apply_world_change_set(
            change_set,
            routes=self.routes,
            record_event=self.world_change_event_recorder(recording),
            location_index=self._location_id_index,
        )
        if not stored_records:
            return None
        record = stored_records[0]
        world_conflict_pressure.apply_occupation_pressure_to_location(
            record,
            location_index=self._location_id_index,
            max_live_traces=self.MAX_LIVE_TRACES,
            world_context=self,
        )
        _apply_caused_language_evolution(self, record, "location_control_changed")
        return record

    def set_route_blocked(self, route_id: str, blocked: bool) -> bool:
        """Legacy mutation helper; prefer ``apply_route_blocked_change`` for canonical history."""
        return apply_route_blocked_state(self.routes, route_id=route_id, blocked=blocked)

    def apply_route_blocked_change(
        self,
        route_id: str,
        blocked: bool,
        *,
        year: Optional[int] = None,
        month: Optional[int] = None,
        day: Optional[int] = None,
        calendar_key: str = "",
        recording: WorldChangeRecording | None = None,
        cause_event_id: Optional[str] = None,
    ) -> WorldEventRecord | None:
        """Set route passability and record the canonical world-change event."""
        command = SetRouteBlockedCommand(
            route_id=RouteId(route_id),
            blocked=blocked,
            year=self.year if year is None else year,
            month=month if month is not None else (recording.month if recording else 1),
            day=day if day is not None else (recording.day if recording else 1),
            calendar_key=calendar_key,
            cause_event_id=None if cause_event_id is None else EventRecordId(cause_event_id),
        )

        def _describe(summary_key: str, render_params: Dict[str, Any], fallback_description: str) -> str:
            return self._world_change_description(
                summary_key=summary_key,
                render_params=render_params,
                fallback_description=fallback_description,
            )

        change_set = build_route_blocked_change_set(
            command,
            routes=self.routes,
            location_ids=set(self._location_id_index),
            location_name=self._route_location_name,
            describe=_describe,
        )
        if change_set is None:
            return None
        stored_records = apply_world_change_set(
            change_set,
            routes=self.routes,
            record_event=self.world_change_event_recorder(recording),
        )
        if not stored_records:
            return None
        record = stored_records[0]
        world_conflict_pressure.apply_route_pressure_to_locations(
            record,
            location_index=self._location_id_index,
            max_live_traces=self.MAX_LIVE_TRACES,
            world_context=self,
        )
        _apply_caused_language_evolution(self, record, "route_blocked" if blocked else "route_reopened")
        return record

    def apply_terrain_cell_change(
        self,
        x: int,
        y: int,
        *,
        biome: Optional[str] = None,
        elevation: Optional[int] = None,
        moisture: Optional[int] = None,
        temperature: Optional[int] = None,
        location_id: Optional[str] = None,
        year: Optional[int] = None,
        month: int = 1,
        day: int = 1,
        calendar_key: str = "",
        recording: WorldChangeRecording | None = None,
        reason_key: str = "",
        cause_event_id: Optional[str] = None,
    ) -> WorldEventRecord | None:
        """Mutate one terrain cell and record the canonical world-change event."""
        from ..terrain import BIOME_TYPES

        location = self.grid.get((x, y))
        if location_id is not None:
            if location_id not in self._location_id_index:
                raise KeyError(location_id)
            if location is None:
                raise ValueError(f"terrain cell ({x}, {y}) is not associated with location {location_id}")
            if location is not None and location.id != location_id:
                raise ValueError(f"terrain cell ({x}, {y}) belongs to location {location.id}, not {location_id}")
        resolved_location_id = location_id if location_id is not None else None if location is None else location.id
        command = MutateTerrainCellCommand(
            x=x,
            y=y,
            biome=biome,
            elevation=elevation,
            moisture=moisture,
            temperature=temperature,
            location_id=None if resolved_location_id is None else LocationId(resolved_location_id),
            year=self.year if year is None else year,
            month=month,
            day=day,
            calendar_key=calendar_key,
            reason_key=reason_key,
            cause_event_id=None if cause_event_id is None else EventRecordId(cause_event_id),
        )

        def _describe(summary_key: str, render_params: Dict[str, Any], fallback_description: str) -> str:
            return self._world_change_description(
                summary_key=summary_key,
                render_params=render_params,
                fallback_description=fallback_description,
            )

        change_set = build_terrain_cell_mutation_change_set(
            command,
            terrain_map=self.terrain_map,
            allowed_biomes=BIOME_TYPES,
            describe=_describe,
        )
        if change_set is None:
            return None
        stored_records = apply_world_change_set(
            change_set,
            routes=self.routes,
            terrain_map=self.terrain_map,
            record_event=self.world_change_event_recorder(recording),
        )
        if not stored_records:
            return None
        record = stored_records[0]
        world_conflict_pressure.apply_terrain_pressure_to_location(
            record,
            location_index=self._location_id_index,
            max_live_traces=self.MAX_LIVE_TRACES,
            world_context=self,
        )
        _apply_caused_language_evolution(self, record, reason_key or "terrain_cell_mutated")
        return record

    def get_memorials_for_location(self, location_id: str) -> List[MemorialRecord]:
        """Return all ``MemorialRecord`` objects associated with a location."""
        return list(
            memorials_for_location(
                location_index=self._location_id_index,
                memorials=self.memorials,
                location_id=location_id,
            )
        )
