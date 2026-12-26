"""One owner's explicit use of carried silver to reopen one closed link."""

from dataclasses import asdict, dataclass
from typing import Any

from .models import AssetRef, identifier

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


def validate_repair_events(world: Any, key: str, receipt: dict[str, Any], records: dict[str, Any]) -> None:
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
            or work.render_params.get("quantity") != ROAD_SILVER or work.absolute_day != receipt["tick"]
            or work.render_params.get("adventure_id") != key.removeprefix("cargo:").removesuffix(":deliver")):
        raise ValueError("Road repair disagrees with its authorization or receipt")
    _validate_reopening(records, work, order)


def _validate_reopening(records: dict[str, Any], work: Any, order: RepairOrder) -> None:
    previous = None
    matched = False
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
            matched = True
        previous = record
    if not matched:
        raise ValueError("Missing canonical reopening for road repair")
