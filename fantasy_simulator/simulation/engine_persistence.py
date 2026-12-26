"""Serialization helpers for :class:`~.engine.Simulator`."""

from __future__ import annotations

import ast
import math
import random
from typing import TYPE_CHECKING, Any, Dict, Optional

from ..adventure.rescue import validate_rescue_care
from ..character_model.culture import validate_memberships
from ..i18n import get_locale
from ..narrative.template_history import TemplateHistory
from ..world_core.schema import CURRENT_SCHEMA_VERSION, saved_integer
from ..world_event.watch import WatchTarget
from .choice_receipts import ChoiceReceipt, read_command_state, write_command_state
from .timeline_seasons import SEASONAL_ATTRIBUTES, SeasonalDelta

if TYPE_CHECKING:
    from ..world import World
    from ..world_location.state import LocationState


def _validate_progress(data: Dict[str, Any]) -> None:
    for key in (
        "events_per_year", "adventure_steps_per_year", "world_changes_per_year",
        "current_month", "current_day", "elapsed_days", "start_year", "starting_population",
    ):
        if key in data:
            saved_integer(data[key], key)
    if not isinstance(data.get("population_maintenance_enabled", True), bool):
        raise ValueError("population_maintenance_enabled must be a boolean")


def _validate_active_journeys(world: World) -> None:
    from ..adventure.routing import validate_itinerary_references
    from .adventure_objectives import validate_rescue_dispatch
    from ..adventure.search import validate_search_dispatches
    from .adventure_transaction import affected_characters

    validate_search_dispatches(world)
    assigned: dict[str, str] = {}
    for run in world.active_adventures:
        validate_itinerary_references(world, run)
        affected_characters(world, run)
        validate_rescue_dispatch(world, run)
        for key in run.member_ids:
            if key in assigned:
                raise ValueError(f"Adventure member belongs to multiple runs: {key!r}")
            assigned[key] = run.adventure_id
    for actor in world.characters:
        if actor.active_adventure_id is not None and actor.active_adventure_id != assigned.get(actor.char_id):
            raise ValueError(f"Character references an unrelated active adventure: {actor.char_id!r}")


def _seasonal_delta(
    entry: object, sites: dict[str, LocationState], seen: set[tuple[str, str]],
) -> SeasonalDelta:
    """Each reversal must affect one live site and field exactly once."""
    if not isinstance(entry, dict):
        raise ValueError("Invalid seasonal modifier entry")
    site_id = entry.get("location_id")
    attr = entry.get("attribute")
    if not isinstance(site_id, str) or not site_id or site_id not in sites:
        raise ValueError("Unknown seasonal modifier location")
    if not isinstance(attr, str) or attr not in SEASONAL_ATTRIBUTES:
        raise ValueError("Unknown seasonal modifier attribute")
    if (site_id, attr) in seen:
        raise ValueError("Duplicate seasonal modifier")
    delta = saved_integer(entry.get("applied_delta"), "seasonal modifier delta")
    # Store the actual difference between two clamped values, independent of later rule changes.
    if not -100 <= delta <= 100:
        raise ValueError("Impossible seasonal modifier delta")
    seen.add((site_id, attr))
    return sites[site_id], attr, delta


class EnginePersistenceMixin:
    """Persist and restore simulator-owned state."""

    if TYPE_CHECKING:
        world: World
        state_revision: int
        choice_command_receipts: dict[str, ChoiceReceipt]
        watch_target: WatchTarget | None
        events_per_year: int
        adventure_steps_per_year: int
        world_changes_per_year: int
        population_maintenance_enabled: bool
        current_month: int
        current_day: int
        elapsed_days: int
        start_year: int
        starting_population: int
        rng: random.Random
        id_rng: random.Random
        _active_seasonal_deltas: list[SeasonalDelta]
        memorial_template_history: TemplateHistory
        alias_template_history: TemplateHistory

        def __init__(self, world: World, *, events_per_year: int, adventure_steps_per_year: int,
                     world_changes_per_year: int, population_maintenance_enabled: bool) -> None: ...

    @staticmethod
    def _id_seed_from_seed(seed: Optional[int]) -> Optional[int]:
        # A new unseeded game gets independent streams. Zero is an explicit seed.
        return None if seed is None else seed ^ 0x5EED5EED

    @staticmethod
    def _legacy_seed(data: Dict[str, Any]) -> int:
        """Stable starting point when a save lacks a usable stream state."""
        world_data = data.get("world", {})
        seed = world_data.get("year", 0)
        for count in (
            len(data.get("history", [])),
            len(world_data.get("event_records", [])),
            len(world_data.get("active_adventures", [])),
            len(world_data.get("completed_adventures", [])),
        ):
            seed = (seed * 1_000_003 + count) & ((1 << 64) - 1)
        return seed

    @staticmethod
    def _restore_rng_state(rng: random.Random, state_repr: Optional[str]) -> bool:
        if state_repr is None:
            return False
        try:
            parsed = ast.literal_eval(state_repr)
            if (
                isinstance(parsed, tuple)
                and len(parsed) == 3
                and type(parsed[0]) is int
                and isinstance(parsed[1], tuple)
                and all(type(word) is int for word in parsed[1])
                and (parsed[2] is None or (isinstance(parsed[2], float) and math.isfinite(parsed[2])))
            ):
                rng.setstate(parsed)
                return True
        except (ValueError, SyntaxError, TypeError, OverflowError, RecursionError):
            return False
        return False

    def _serialize_active_seasonal_deltas(self) -> list[dict[str, Any]]:
        """Return in-progress seasonal modifiers in a save-friendly shape."""
        sites = {site.id: site for site in self.world.grid.values()}
        seen: set[tuple[str, str]] = set()
        payload: list[dict[str, Any]] = []
        for loc, attr, applied_delta in self._active_seasonal_deltas:
            entry = {"location_id": getattr(loc, "id", None), "attribute": attr, "applied_delta": applied_delta}
            bound, _, _ = _seasonal_delta(entry, sites, seen)
            if bound is not loc:
                raise ValueError("Detached seasonal modifier location")
            payload.append(entry)
        return payload

    @staticmethod
    def _restore_active_seasonal_deltas(world: World, payload: object) -> list[SeasonalDelta]:
        """Rebind serialized seasonal modifiers to loaded LocationState objects."""
        if not isinstance(payload, list):
            raise ValueError("Invalid seasonal modifier list")
        sites = {site.id: site for site in world.grid.values()}
        seen: set[tuple[str, str]] = set()
        return [_seasonal_delta(entry, sites, seen) for entry in payload]

    def to_dict(self) -> Dict[str, Any]:
        """Serialise simulator state.

        ``event_records`` is the canonical event store by policy.
        Compatibility adapters (``history``/``event_log``) are projected at
        runtime and are no longer serialized as first-class save payload fields.
        Loader paths keep backward compatibility with older snapshots that still
        contain the legacy fields.
        """
        from ..assets.persistence import validate_asset_references
        validate_asset_references(self.world)
        from ..adventure.cargo_validation import validate_cargo_shipments
        validate_cargo_shipments(self.world)
        validate_rescue_care(self.world)
        _validate_active_journeys(self.world)
        validate_memberships(self.world._setting_bundle.world_definition, self.world.characters)
        data = {
            "schema_version": CURRENT_SCHEMA_VERSION,
            "world": self.world.to_dict(),
            "characters": [char.to_dict() for char in self.world.characters],
            "events_per_year": self.events_per_year,
            "adventure_steps_per_year": self.adventure_steps_per_year,
            "world_changes_per_year": self.world_changes_per_year,
            "population_maintenance_enabled": self.population_maintenance_enabled,
            "current_month": self.current_month,
            "current_day": self.current_day,
            "elapsed_days": self.elapsed_days,
            "start_year": self.start_year,
            "starting_population": self.starting_population,
            "locale": get_locale(),
            "rng_state": repr(self.rng.getstate()),
            "id_rng_state": repr(self.id_rng.getstate()),
            "active_seasonal_deltas": self._serialize_active_seasonal_deltas(),
            "memorial_template_history": self.memorial_template_history.to_dict(),
            "alias_template_history": self.alias_template_history.to_dict(),
        }
        commands = write_command_state(self.world, self.state_revision, self.choice_command_receipts)
        if self.state_revision:
            data["command_state"] = commands
        if self.watch_target is not None:
            self.watch_target.validate(self.world)
            data["watch_target"] = self.watch_target.to_dict()
        _validate_progress(data)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]):
        """Rebuild simulation state without changing the caller's UI locale."""
        from ..character import Character
        from ..world import World

        _validate_progress(data)
        world = World.from_dict(data["world"])
        characters = []
        for char_data in data.get("characters", []):
            character = Character.from_dict(
                char_data,
                location_resolver=world.resolve_location_id_from_name,
            )
            character.location_id = (
                world.normalize_location_id(
                    character.location_id,
                    location_name=char_data.get("location"),
                )
                or character.location_id
            )
            characters.append(character)
        world.characters = characters
        validate_memberships(world._setting_bundle.world_definition, characters)
        validate_rescue_care(world)
        world.normalize_after_load()
        from ..assets.persistence import validate_asset_references
        validate_asset_references(world)
        from ..adventure.cargo_validation import validate_cargo_shipments
        validate_cargo_shipments(world)
        _validate_active_journeys(world)
        sim = cls(
            world,
            events_per_year=data.get("events_per_year", 8),
            adventure_steps_per_year=data.get("adventure_steps_per_year", 3),
            world_changes_per_year=data.get("world_changes_per_year", 0),
            population_maintenance_enabled=data.get("population_maintenance_enabled", True),
        )
        sim.state_revision, sim.choice_command_receipts = read_command_state(
            world, data.get("command_state", {"revision": 0, "choice_receipts": []}),
        )
        if "watch_target" in data:
            sim.watch_target = WatchTarget.from_dict(data["watch_target"], world)
        # Recover only the missing stream. Preserve the historical ID sequence
        # even when the same save is missing both states.
        if not sim._restore_rng_state(sim.rng, data.get("rng_state")):
            sim.rng.seed(sim._legacy_seed(data))
        if not sim._restore_rng_state(sim.id_rng, data.get("id_rng_state")):
            sim.id_rng.seed(sim._id_seed_from_seed(sim._legacy_seed(data)))
        sim.current_month, sim.current_day = sim.world.clamp_calendar_position(
            data.get("current_month", 1),
            data.get("current_day", 1),
        )
        sim.elapsed_days = max(0, data.get("elapsed_days", 0))
        sim.start_year = data.get("start_year", sim.world.year)
        sim.starting_population = data.get("starting_population", sum(char.alive for char in sim.world.characters))
        sim._active_seasonal_deltas = sim._restore_active_seasonal_deltas(
            sim.world,
            data.get("active_seasonal_deltas", []),
        )
        sim.memorial_template_history = TemplateHistory.from_dict(
            data.get("memorial_template_history", {})
        )
        sim.alias_template_history = TemplateHistory.from_dict(
            data.get("alias_template_history", {})
        )
        return sim
