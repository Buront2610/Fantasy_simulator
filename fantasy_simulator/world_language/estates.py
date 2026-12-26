"""Reading in place, tied to a dated death and the last receipt for this original."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..adventure.estate import estate_reference
from ..assets.models import identifier
from .inscriptions import reading_for

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord


def estate_page(
    world: World, reference: dict[str, Any], reader_id: str,
) -> tuple[dict[str, Any], tuple[str, ...]] | None:
    item = world.assets.artifacts[reference["artifact_id"]]
    reader = world.get_character_by_id(reader_id)
    keeper = world.get_character_by_id(reference["keeper_id"])
    death = world.get_event_by_id(reference["estate_event_id"])
    if (not death or not death.location_id or not keeper or keeper.alive or not reader or not reader.alive
            or item.history[-1] != reference["custody_operation"]):
        return None
    reading = reading_for(world, item, reader)
    if not reading or not reading.words:
        return None
    previous = next((n for n in reversed(world.get_events_by_kind("inscription_studied"))
                     if n.render_params["artifact_id"] == item.artifact_id), None)
    receipt = world.assets.operations[item.history[-1]]
    causes = (receipt["event_id"], *((previous.record_id,) if previous else ()), death.record_id)
    params = {
        **reference, "reader": reader.name, "keeper": keeper.name, "pupil": "",
        "original": reading.text.to_dict(), "site_name_at_study": world.location_name(death.location_id),
        "words": sorted(reading.words), "proficiency": reading.proficiency, "survey": None, "taught_root": None,
    }
    return params, causes


def _documented_copy(
    world: Any, params: dict[str, Any], death: WorldEventRecord, day: int,
) -> dict[str, str]:
    op = identifier(params.get("custody_operation"), "estate custody")
    proof = estate_reference(world.assets, death, op)
    item = world.assets.artifacts[proof["artifact_id"]]
    if any(world.assets.operations[k]["tick"] < day for k in item.history[item.history.index(op) + 1:]):
        raise ValueError("Expired estate custody")
    return proof


def _validate_parties(world: Any, actor: str, keeper_id: str) -> None:
    keeper = world.get_character_by_id(keeper_id)
    if not keeper or keeper.alive or not world.get_character_by_id(actor):
        raise ValueError("Missing estate reader or deceased keeper")


def validate_estate(
    world: Any, event: WorldEventRecord, params: dict[str, Any],
    deaths: dict[str, WorldEventRecord], characters: bool,
) -> None:
    death = deaths.get(identifier(params.get("estate_event_id"), "estate death"))
    if not death or death.absolute_day >= event.absolute_day or death.record_id not in event.cause_event_ids:
        raise ValueError("Missing earlier estate death")
    proof = _documented_copy(world, params, death, event.absolute_day)
    actor = identifier(event.primary_actor_id, "estate reader")
    if (any(params.get(k) != v for k, v in proof.items()) or actor == proof["keeper_id"]
            or event.secondary_actor_ids or params.get("survey") is not None or params.get("taught_root") is not None):
        raise ValueError("Invalid estate reader or custody")
    if characters:
        _validate_parties(world, actor, proof["keeper_id"])
    if event.kind == "adventure_started":
        if (event.summary_key != "events.estate_departure.summary" or params != proof
                or event.location_id == death.location_id):
            raise ValueError("Invalid estate departure")
    elif (event.location_id != death.location_id or not params.get("words")
          or event.summary_key != "events.estate_recorded.summary"
          or ("adventure_id" in params) != ("estate_departure_id" in params)):
        raise ValueError("Invalid estate reading or location")
