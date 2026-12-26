"""Read the two dates together without inferring why someone volunteered."""

from __future__ import annotations

from typing import Iterable

from ..i18n import tr
from ..world import World
from ..world_event.models import WorldEventRecord
from ..world_history.witnesses import reciprocal_rescues


def _when(world: World, record: WorldEventRecord) -> str:
    date = tr("event_log_prefix_day", year=record.year, month=record.month, day=record.day)
    if record.location_id and world.get_location_by_id(record.location_id):
        return tr("rescue.at", date=date, place=world.location_name(record.location_id))
    return date


def rescue_memories(world: World, events: Iterable[WorldEventRecord], actor_id: str) -> dict[str, str]:
    """Key each reversal by its later event so a timeline can attach it exactly once."""
    memories = {}
    for earlier, later in reciprocal_rescues(events, actor_id):
        first = world.get_character_by_id(earlier.primary_actor_id or "")
        second = world.get_character_by_id(later.primary_actor_id or "")
        if first and second:
            memories[later.record_id] = tr(
                "rescue.reversal", first=first.name, second=second.name,
                then=_when(world, earlier), now=_when(world, later),
            )
    return memories
