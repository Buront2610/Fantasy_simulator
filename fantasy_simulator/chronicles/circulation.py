"""Distribute published translations along journeys that actually happened."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from .archive import BURIAL_YEARS, Archive
from .caravans import check_carrier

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
    if not archive.usage or not archive.usage.definition.regional_annals:
        raise ValueError("No manuscript network in this world")
    copy = event.render_params["manuscript"]
    if not isinstance(copy, dict):
        raise ValueError("Invalid manuscript journey")
    origin, target = check_carrier(world, event, copy.get("route"), characters=characters)
    selected = _select(archive, origin, target)
    if not selected:
        raise ValueError("No new translation to carry")
    publication, source = selected
    if (copy != dict(publication=publication, source=source.record_id, route=copy["route"])
            or source.record_id not in event.cause_event_ids
            or (event.year, event.month, event.day) < (source.year, source.month, source.day)):
        raise ValueError("Invalid chain of manuscript deliveries")
