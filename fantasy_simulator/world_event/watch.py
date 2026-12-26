"""Persistent character and place bookmarks over the recorded history."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .index import location_ids_for_record

if TYPE_CHECKING:
    from ..world import World
    from .models import WorldEventRecord


@dataclass(frozen=True)
class WatchTarget:
    kind: str
    target_id: str

    def validate(self, world: World) -> None:
        if not isinstance(self.target_id, str) or not self.target_id:
            raise ValueError("Invalid watch reference")
        if self.kind == "character" and world.get_character_by_id(self.target_id) is not None:
            return
        if self.kind == "location" and world.get_location_by_id(self.target_id) is not None:
            return
        raise ValueError("Unknown watch target")

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "target_id": self.target_id}

    @classmethod
    def from_dict(cls, payload: Any, world: World) -> WatchTarget:
        if not isinstance(payload, dict) or set(payload) != {"kind", "target_id"}:
            raise ValueError("Expected a character or location bookmark")
        target = cls(**payload)
        target.validate(world)
        return target

    def includes(self, world: World, event: WorldEventRecord) -> bool:
        if self.kind == "location":
            return self.target_id in location_ids_for_record(event)
        if self.target_id in (event.primary_actor_id, *event.secondary_actor_ids):
            return True
        if event.kind == "inscription_studied" and event.render_params.get("keeper_id") == self.target_id:
            return True
        if event.kind == "archive_consulted":
            note = world.get_event_by_id(event.render_params.get("note_id", ""))
            return note is not None and note.primary_actor_id == self.target_id
        return event.render_params.get("rescue_target_id") == self.target_id
