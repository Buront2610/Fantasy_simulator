"""Distribute published translations along journeys that actually happened."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from .archive import BURIAL_YEARS, Archive
from .caravans import joins

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord


def _select(archive: Archive, origin: str, target: str) -> tuple[str, WorldEventRecord] | None:
    """Take one new volume, preferring the most recent addition to the local shelf."""
    known = archive.shelves.get(target, {})
    for volume, deposit in reversed(archive.shelves.get(origin, {}).items()):
        if volume not in known:
            return volume, deposit
    return None


def carry_copy(world: World, event: WorldEventRecord, leg: tuple[str, str, str]) -> WorldEventRecord:
    origin, target, route = leg
    if world.year - world.language_origin_year < BURIAL_YEARS:
        return event
    selection = _select(Archive.current(world), origin, target)
    if not selection:
        return event
    volume, source = selection
    copy = dict(publication=volume, source=source.record_id, route=route)
    causes = list(dict.fromkeys([*event.cause_event_ids, source.record_id]))
    return replace(event, render_params={**event.render_params, "manuscript": copy}, cause_event_ids=causes)


def verify_copy(world: World, archive: Archive, event: WorldEventRecord, *, characters: bool) -> None:
    params = event.render_params
    origin = params.get("from_location_id")
    target = event.location_id
    copy = params["manuscript"]
    if (event.kind != "journey" or event.summary_key != "events.journey.summary" or event.visibility != "public"
            or not event.primary_actor_id or (characters and not world.get_character_by_id(event.primary_actor_id))
            or not isinstance(origin, str) or not target or origin == target or target != params.get("to_location_id")
            or not isinstance(params.get("name"), str) or not params["name"].strip()
            or not isinstance(copy, dict) or not joins(world, copy.get("route"), origin, target)):
        raise ValueError("Invalid manuscript journey")
    selected = _select(archive, origin, target)
    if not selected:
        raise ValueError("No new translation to carry")
    publication, source = selected
    if (copy != dict(publication=publication, source=source.record_id, route=copy["route"])
            or source.record_id not in event.cause_event_ids or event.year > world.year
            or (event.year, event.month, event.day) < (source.year, source.month, source.day)):
        raise ValueError("Invalid chain of manuscript deliveries")
