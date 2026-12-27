"""One owner's explicit use of carried silver to reopen one closed link."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from .models import AssetRef, identifier

if TYPE_CHECKING:
    from ..world_event.models import WorldEventRecord

ROAD_SILVER = 3


@dataclass(frozen=True)
class RepairOrder:
    route_id: str
    destination: str
    other_end: str
    closure_event_id: str | None = None

    def __post_init__(self) -> None:
        identifier(self.route_id, "repair route")
        identifier(self.destination, "work site")
        identifier(self.other_end, "opposite site")
        if self.destination == self.other_end:
            raise ValueError("A repair requires two distinct sites")
        if self.closure_event_id is not None:
            identifier(self.closure_event_id, "closure event")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RepairOrder":
        if not isinstance(data, dict) or set(data) != {"route_id", "destination", "other_end", "closure_event_id"}:
            raise ValueError("Invalid road repair order")
        return cls(**data)


def spend_silver(ledger: Any, order: RepairOrder, owner: AssetRef, adventure_id: str, tick: int) -> str:
    """Debit the carrier's own hands. Deposits and other people's goods are out of scope."""
    key = f"cargo:{adventure_id}:deliver"
    request = {"kind": "road_repair", "resource": "moon_silver", "quantity": ROAD_SILVER,
               "owner": owner.to_dict(), "holder": owner.to_dict(), "tick": tick, "repair": order.to_dict()}
    if key in ledger.operations:
        raise ValueError("Shipment has already been received")
    ledger._validate_tick(tick)
    validate_repair_receipt(ledger, key, request)
    source = ("moon_silver", owner, owner)
    remaining = ledger.stocks.get(source, 0) - ROAD_SILVER
    if remaining < 0:
        raise ValueError("Insufficient carried silver")
    if remaining:
        ledger.stocks[source] = remaining
    else:
        del ledger.stocks[source]
    ledger.operations[key] = {**request, "event_id": None}
    return key


def validate_repair_receipt(ledger: Any, key: str, receipt: dict[str, Any]) -> None:
    RepairOrder.from_dict(receipt.get("repair", {}))
    shipment, _, action = key.rpartition(":")
    load = ledger.operations.get(f"{shipment}:load", {})
    owner = receipt.get("owner")
    if (not shipment.startswith("cargo:") or action != "deliver" or not isinstance(owner, dict)
            or owner.get("kind") != "character" or receipt.get("holder") != owner
            or receipt.get("resource") != "moon_silver" or type(receipt.get("quantity")) is not int
            or receipt["quantity"] != ROAD_SILVER or load.get("kind") != "stock_transfer"
            or load.get("resource") != "moon_silver" or load.get("quantity") != ROAD_SILVER
            or load.get("new_holder") != owner or load.get("new_owner") != owner or load.get("owner") != owner
            or not load.get("event_id") or type(load.get("tick")) is not int or load["tick"] > receipt["tick"]):
        raise ValueError("Road repair has no matching load of private silver")


def validate_repair_events(world: Any, key: str, receipt: dict[str, Any], records: dict[str, Any]) -> str:
    """Receipts survive pruning of the adventure itself, including the original authorization."""
    order = RepairOrder.from_dict(receipt["repair"])
    load = world.assets.operations[key.removesuffix("deliver") + "load"]
    start = records.get(load["event_id"])
    work = records.get(identifier(receipt.get("event_id"), "repair receipt event"))
    carrier_id = receipt["owner"]["id"]
    if (start is None or start.kind != "adventure_started" or start.primary_actor_id != carrier_id
            or start.render_params.get("repair") != receipt["repair"]
            or start.absolute_day != load["tick"]
            or (order.closure_event_id is not None and order.closure_event_id not in start.cause_event_ids)
            or work is None or work.kind != "adventure_road_repaired" or work.primary_actor_id != carrier_id
            or work.location_id != order.destination or work.render_params.get("repair") != receipt["repair"]
            or type(work.render_params.get("quantity")) is not int
            or work.render_params["quantity"] != ROAD_SILVER or work.absolute_day != receipt["tick"]
            or work.render_params.get("adventure_id") != key.removeprefix("cargo:").removesuffix(":deliver")):
        raise ValueError("Road repair disagrees with its authorization or receipt")
    survey = start.render_params.get("survey_id")
    if (work.render_params.get("survey_id") != survey or (survey and survey not in work.cause_event_ids)):
        raise ValueError("Roadwork cites a different survey from the departure")
    return _validate_reopening(records, work, order)


def _validate_reopening(records: dict[str, Any], work: Any, order: RepairOrder) -> str:
    previous = None
    matched: str | None = None
    for record in records.values():
        if (record.kind not in ("route_blocked", "route_reopened")
                or record.render_params.get("route_id") != order.route_id):
            continue
        if record.kind == "route_reopened" and work.record_id in record.cause_event_ids:
            endpoints = {record.render_params.get(key) for key in ("from_location_id", "to_location_id")}
            if (matched or endpoints != {order.destination, order.other_end}
                    or (previous is not None and previous.kind != "route_blocked")
                    or (previous.record_id if previous else None) != order.closure_event_id
                    or work.absolute_day != record.absolute_day):
                raise ValueError("Road repair refers to a different closure")
            matched = record.record_id
        previous = record
    if not matched:
        raise ValueError("Missing canonical reopening for road repair")
    return matched


def require_survey(note: WorldEventRecord | None, order: RepairOrder, departure: int) -> None:
    """Only a completed inspection of this closure can support a shipment."""
    if (not note or note.kind != "inscription_studied" or note.absolute_day >= departure
            or note.render_params.get("survey") != order.to_dict() or not order.closure_event_id
            or order.closure_event_id not in note.cause_event_ids):
        raise ValueError("Road repair requires the matching survey before departure")


def _validate_survey_dispatch(
    start: WorldEventRecord, records: dict[str, WorldEventRecord], current: dict[str, str],
) -> None:
    if "cautious_work" in start.render_params and start.render_params["cautious_work"] is not True:
        raise ValueError("Invalid survey work instruction")
    survey = identifier(start.render_params.get("survey_id"), "repair survey")
    order = RepairOrder.from_dict(start.render_params.get("repair", {}))
    if (survey not in start.cause_event_ids or order.closure_event_id not in start.cause_event_ids
            or current.get(order.route_id) != order.closure_event_id):
        raise ValueError("Departure has no current survey evidence")
    require_survey(records.get(survey), order, start.absolute_day)


def validate_road_history(
    world: Any, records: dict[str, WorldEventRecord], paid_openings: dict[str, WorldEventRecord], *, characters: bool,
) -> None:
    """Only the opening still in force at arrival can explain this journey."""
    current: dict[str, str] = {}
    seen = set()
    for record in records.values():
        params = record.render_params
        if record.kind == "adventure_started" and ("survey_id" in params or "cautious_work" in params):
            _validate_survey_dispatch(record, records, current)
        if record.kind in ("route_blocked", "route_reopened"):
            if isinstance(route := params.get("route_id"), str):
                current[route] = record.record_id
        if record.kind != "adventure_repaired_crossing":
            continue
        opening_id = identifier(params.get("reopening_id"), "crossing opening")
        mission = identifier(params.get("adventure_id"), "crossing adventure")
        work = paid_openings.get(opening_id)
        if (not work or current.get(work.render_params["repair"]["route_id"]) != opening_id
                or opening_id not in record.cause_event_ids or (mission, opening_id) in seen):
            raise ValueError("Missing, superseded or repeated road crossing evidence")
        seen.add((mission, opening_id))
        _validate_journey(record, work, records, mission)
        if characters and world.get_character_by_id(record.primary_actor_id) is None:
            raise ValueError("Unknown road crossing leader")
        run = world.get_adventure_by_id(mission)
        if run and (run.character_id != record.primary_actor_id or record.record_id not in run.related_event_ids):
            raise ValueError("Road crossing disagrees with the retained adventure")


def _validate_saving(record: WorldEventRecord, work: WorldEventRecord) -> None:
    params = record.render_params
    days, saved = params.get("days"), params.get("days_saved")
    # A missing alternative means reconnection. It cannot be quoted as a numerical saving.
    summary = "events.adventure_reconnected.summary" if saved is None else "events.adventure_repaired_crossing.summary"
    if (type(days) is not int or days <= 0 or record.absolute_day - days < work.absolute_day
            or "days_saved" not in params or (saved is not None and (type(saved) is not int or saved <= 0))
            or record.summary_key != summary):
        raise ValueError("Invalid road crossing duration or saving")


def _validate_journey(
    record: WorldEventRecord, work: WorldEventRecord, records: dict[str, WorldEventRecord], mission: str,
) -> None:
    _validate_saving(record, work)
    params = record.render_params
    order = work.render_params["repair"]
    roles = {member: "companion" for member in record.secondary_actor_ids}
    leader = identifier(record.primary_actor_id, "crossing leader")
    roles[leader] = "leader"
    if (params.get("builder_id") != work.primary_actor_id or params.get("builder") != work.render_params.get("name")
            or params.get("route_id") != order["route_id"] or params.get("location_id") != record.location_id
            or record.location_id not in (order["destination"], order["other_end"])
            or leader != params.get("primary_actor_id") or params.get("participant_roles") != roles):
        raise ValueError("Road crossing disagrees with the work or the traveler")
    for cause_id in record.cause_event_ids:
        cause = records.get(cause_id)
        if (cause and cause.kind.startswith("adventure_")
                and cause.render_params.get("adventure_id", mission) != mission):
            raise ValueError("Road crossing belongs to another adventure")
