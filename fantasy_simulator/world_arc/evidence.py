"""Check the persistent war process against the events that started, advanced and closed it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Mapping

from .management import war_pair

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from . import WorldArc


def _event_date(event: WorldEventRecord) -> tuple[int, int, int]:
    # Older annual events use zero for an unknown month or day. WorldArc.touch normalizes these.
    return event.year, max(1, event.month), max(1, event.day)


def _participants(event: WorldEventRecord) -> tuple[str, str]:
    params = event.render_params
    aggressor, target = params.get("aggressor_faction_id"), params.get("target_faction_id")
    if not isinstance(aggressor, str) or not isinstance(target, str) or not aggressor.strip() or not target.strip():
        raise ValueError("War record requires two faction IDs")
    if aggressor.strip() == target.strip():
        raise ValueError("War record must identify two distinct factions")
    belligerents = params.get("belligerent_faction_ids", [aggressor, target])
    if not isinstance(belligerents, (tuple, list)) or list(belligerents) != [aggressor, target]:
        raise ValueError("War record belligerents disagree with its factions")
    return aggressor, target


def _validate_battle(event: WorldEventRecord, pair: tuple[str, str]) -> None:
    # v8 location-only battles may have none of these fields.
    params = event.render_params
    factions = params.get("participant_faction_ids", pair)
    if not isinstance(factions, (list, tuple)) or tuple(factions) not in (pair, pair[::-1]):
        raise ValueError("Battle belongs to another faction pair")
    for first, second in (("attacker_faction_id", "defender_faction_id"), ("winner_faction_id", "loser_faction_id")):
        if first in params or second in params:
            if (params.get(first), params.get(second)) not in (pair, pair[::-1]):
                raise ValueError("Battle names factions outside the war")


def _validate_declaration(world: World, arc: WorldArc, event: WorldEventRecord) -> tuple[str, str]:
    if event.kind != "war_declared" or event.record_id != arc.cause_event_id:
        raise ValueError("War arc must start with its declaration")
    aggressor, target = _participants(event)
    if (aggressor, target) != arc.participant_faction_ids:
        raise ValueError("War arc participants differ from the declaration")
    for key, expected in (("aggressor_faction_id", aggressor), ("target_faction_id", target),
                          ("declaration_record_id", event.record_id)):
        if arc.metadata.get(key, expected) != expected:
            raise ValueError(f"War arc {key} differs from the declaration")
    if (arc.start_year, arc.start_month, arc.start_day) != _event_date(event):
        raise ValueError("War arc start date differs from the declaration")
    places = event.render_params.get("location_ids", [])
    if isinstance(places, str):
        places = [places]
    if not isinstance(places, list) or any(not isinstance(key, str) for key in places):
        raise ValueError("War declaration requires valid location IDs")
    if arc.location_ids != tuple(world.normalize_location_id(key) for key in places):
        raise ValueError("War arc locations differ from the declaration")
    if arc.is_active and any(world.get_location_by_id(key) is None for key in arc.location_ids):
        raise ValueError("Active war arc has an unknown location")
    return war_pair(aggressor, target)


def _validate_war(world: World, arc: WorldArc, history: list[WorldEventRecord]) -> None:
    if not history or arc.phase not in ("active", "resolved"):
        raise ValueError("War arc requires a declaration and a valid phase")
    pair = _validate_declaration(world, arc, history[0])
    last = history[-1]
    if (arc.last_year, arc.last_month, arc.last_day) != _event_date(last):
        raise ValueError("War arc date differs from its last event")
    for event in history:
        if event.render_params.get("arc_id", arc.arc_id) != arc.arc_id:
            raise ValueError("War event belongs to another arc")
        if event.kind in ("war_declared", "war_ended") and war_pair(*_participants(event)) != pair:
            raise ValueError("War event refers to another faction pair")
        if event.kind == "war_battle":
            _validate_battle(event, pair)
        if event.kind == "war_ended" and event is not last:
            raise ValueError("War arc continued after its resolution")
    resolved = last.kind == "war_ended"
    if resolved != (arc.phase == "resolved"):
        raise ValueError("War arc phase differs from its last event")
    if arc.metadata.get("resolution_record_id") != (last.record_id if resolved else None):
        raise ValueError("War arc has an inconsistent resolution record")


def _check_war_timelines(world: World, owners: dict[str, WorldArc]) -> None:
    """Cross-check from the map's side too. A truncated arc cannot undo a recorded peace."""
    open_wars: dict[tuple[str, str], WorldArc] = {}
    positions: dict[str, int] = {}
    for event in world.event_records:
        owner = owners.get(event.record_id)
        if owner is not None:
            position = positions.get(owner.arc_id, 0)
            if owner.related_event_ids[position] != event.record_id:
                raise ValueError("War events must follow the order of the world history")
            positions[owner.arc_id] = position + 1
        if event.kind == "war_battle" and "arc_id" in event.render_params and owner is None:
            raise ValueError("Battle refers to a war that does not contain it")
        if event.kind not in ("war_declared", "war_ended"):
            continue
        # Older descriptive entries may have only a kind. They did not start a process.
        if owner is None and not _is_war_command(event):
            continue
        pair = war_pair(*_participants(event))
        if event.kind == "war_declared":
            if owner is None or open_wars.setdefault(pair, owner) is not owner:
                raise ValueError("Declaration is missing its war or starts a second one before peace")
        elif open_wars.pop(pair, None) is not owner:
            # A war already in the setting can end without a declaration in the log.
            raise ValueError("Peace is missing from the declared war")


def _is_war_command(event: WorldEventRecord) -> bool:
    return event.summary_key == f"events.{event.kind}.summary" or (
        "aggressor_faction_id" in event.render_params and "target_faction_id" in event.render_params
    )


def validate_world_arcs(world: World, records: Mapping[str, WorldEventRecord]) -> None:
    """Both serialization directions must keep the evidence needed by the next war pulse."""
    seen: set[str] = set()
    owners: dict[str, WorldArc] = {}
    for arc in world.world_arcs:
        if not arc.arc_id.strip() or arc.arc_id in seen:
            raise ValueError("World arc IDs must be unique and non-empty")
        seen.add(arc.arc_id)
        if arc.cause_event_id is not None and arc.cause_event_id not in records:
            raise ValueError("World arc has an unknown cause")
        links = arc.related_event_ids
        if len(set(links)) != len(links) or any(key not in records for key in links):
            raise ValueError("World arc has duplicate or unknown events")
        if arc.kind == "war":
            _validate_war(world, arc, [records[key] for key in links])
            for key in links:
                if key in owners:
                    raise ValueError("Two wars cannot own the same event")
                owners[key] = arc
    _check_war_timelines(world, owners)
