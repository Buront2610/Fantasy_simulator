"""Restore the separate character list without rebuilding history a second time."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..adventure.rescue import validate_rescue_care
from ..character import Character
from ..character_model.culture import validate_memberships

if TYPE_CHECKING:
    from ..world import World


def hydrate_roster(world: World, rows: list[dict[str, Any]]) -> None:
    """Attach the roster after locations and rescue missions have been indexed."""
    characters = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid character record")
        character = Character.from_dict(row, location_resolver=world.resolve_location_id_from_name)
        character.location_id = (
            world.normalize_location_id(character.location_id, location_name=row.get("location"))
            or character.location_id
        )
        characters.append(character)
    world.characters = characters
    validate_memberships(world._setting_bundle.world_definition, characters)
    # Falling back to a default residence must not turn a remote patient into a valid handoff.
    validate_rescue_care(world)
    world.rebuild_char_index()
    world._backfill_watched_actor_tags_after_load()
    world.ensure_valid_character_locations()
