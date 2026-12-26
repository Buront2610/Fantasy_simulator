"""A child can collect a parent's lost original while visiting their dated copy."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..assets.models import AssetRef, identifier
from ..character_model.kinship import build_kinship_index
from ..world_event.injury import DEATH_KINDS, death_subject

if TYPE_CHECKING:
    from ..assets.ledger import AssetLedger
    from ..world import World
    from ..world_event.models import WorldEventRecord


def _lost_at_archive(world: World, note: WorldEventRecord, drop: str, before: int) -> bool:
    writer = note.primary_actor_id
    site = note.location_id
    op = world.assets.operations.get(drop, {})
    if (not writer or not site or op.get("kind") != "artifact_move" or op.get("reason") != "dropped"
            or op.get("artifact_id") != note.render_params["artifact_id"]
            or op.get("new_owner") != AssetRef("character", writer).to_dict()
            or op.get("new_holder") != AssetRef("site", site).to_dict()
            or not note.absolute_day <= op["tick"] < before or not op.get("event_id")):
        return False
    loss = world.get_event_by_id(op["event_id"])
    return bool(loss and loss.location_id == site and loss.absolute_day == op["tick"]
                and loss.kind in ("adventure_injured", "adventure_death")
                and drop in loss.render_params.get("asset_operations", [])
                and any(death_subject(e) == writer and op["tick"] <= e.absolute_day < before
                        for kind in DEATH_KINDS for e in world.get_events_by_kind(kind)))


def _child(world: World, writer: str, student: str) -> bool:
    author = world.get_character_by_id(writer)
    return bool(author and not author.alive and writer in build_kinship_index(world).parents.get(student, ()))


def family_recovery(world: World, note: WorldEventRecord, student: str, today: int) -> str | None:
    item = world.assets.artifacts[note.render_params["artifact_id"]]
    if (item.custodian.kind != "site" or not item.history or not note.primary_actor_id
            or not _lost_at_archive(world, note, item.history[-1], today)
            or not _child(world, note.primary_actor_id, student)):
        return None
    return item.history[-1]


def recover_original(ledger: AssetLedger, params: dict[str, Any], student: str, site: str, tick: int) -> None:
    """Resolve custody on arrival. A different visitor may have got there first."""
    drop = params.get("recovery_operation")
    if not drop:
        return
    item = ledger.artifacts[params["artifact_id"]]
    if item.history[-1] != drop:
        params["recovered_original"] = False
        return
    if item.custodian != AssetRef("site", site):
        raise ValueError("The original was dropped elsewhere")
    key = f"archive:{drop}"
    ledger.move_artifact(item.artifact_id, item.owner, AssetRef("character", student),
                         operation_id=key, tick=tick, reason="recovered")
    params.update(recovered_original=True, asset_operations=[key])


def validate_recovery(
    world: World, event: WorldEventRecord, params: dict[str, Any], note: WorldEventRecord, characters: bool,
) -> None:
    """Check historical transfers against the ledger, even after another change of hands."""
    if "recovery_operation" not in params:
        if "recovered_original" in params or "asset_operations" in params:
            raise ValueError("Unexpected transfer at an archive")
        return
    drop = identifier(params["recovery_operation"], "lost original")
    student = identifier(event.primary_actor_id, "student")
    writer = identifier(note.primary_actor_id, "parent")
    item = world.assets.artifacts[note.render_params["artifact_id"]]
    if (drop not in item.history or not _lost_at_archive(world, note, drop, event.absolute_day)
            or (characters and not _child(world, writer, student))):
        raise ValueError("No evidence of a parent's original at this archive")
    index = item.history.index(drop) + 1
    following = item.history[index] if index < len(item.history) else None
    op = world.assets.operations[following] if following else {}
    _check_transfer(event, params, drop, student, writer, following, op)


def _check_transfer(
    event: WorldEventRecord, params: dict[str, Any], drop: str, student: str, writer: str,
    following: str | None, op: dict[str, Any],
) -> None:
    if event.kind == "adventure_started":
        if (op.get("tick", event.absolute_day) < event.absolute_day or "recovered_original" in params
                or "asset_operations" in params):
            raise ValueError("Invalid recovery request at departure")
    elif params.get("recovered_original") is False:
        if ("asset_operations" in params or not following or op.get("event_id") == event.record_id
                or op["tick"] > event.absolute_day):
            raise ValueError("No intervening change of custody")
    elif (params.get("recovered_original") is not True or following != f"archive:{drop}"
          or params.get("asset_operations") != [following] or op.get("event_id") != event.record_id
          or op["tick"] != event.absolute_day or op.get("reason") != "recovered"
          or op.get("new_owner") != AssetRef("character", writer).to_dict()
          or op.get("new_holder") != AssetRef("character", student).to_dict()):
        raise ValueError("Invalid family recovery receipt")
