"""A named patient's permission to use one dose, distinct from an ordinary deposit."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from .models import AssetRef, identifier

INGREDIENT = "monster_trophy"
TREATABLE = ("injured", "serious", "dying")


@dataclass(frozen=True)
class MedicineOrder:
    request_id: str
    patient_id: str
    donor_id: str
    deadline: int
    swift: bool = False

    def __post_init__(self) -> None:
        for ref in (self.request_id, self.patient_id, self.donor_id):
            identifier(ref, "medicine order reference")
        if type(self.swift) is not bool:
            raise ValueError("An express order requires a boolean")
        if self.patient_id == self.donor_id or type(self.deadline) is not int or self.deadline < 1:
            raise ValueError("Invalid medicine order")

    @property
    def pace(self) -> str:
        return "swift" if self.swift else "standard"

    @property
    def owner(self) -> AssetRef:
        return AssetRef("character", self.donor_id)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MedicineOrder:
        if not isinstance(data, dict) or set(data) != {"request_id", "patient_id", "donor_id", "deadline", "swift"}:
            raise ValueError("Malformed medicine order")
        return cls(**data)

    def require_request(self, request: Any, destination: str, departure: int) -> None:
        if (request is None or request.kind != "medicine_requested" or request.record_id != self.request_id
                or request.primary_actor_id != self.patient_id or request.location_id != destination
                or type(departure) is not int or type(request.absolute_day) is not int
                or type(request.render_params.get("deadline")) is not int
                or request.render_params.get("deadline") != self.deadline
                or not request.absolute_day <= departure <= self.deadline):
            raise ValueError("Medicine order disagrees with the dated request")


def healed_requests(events: list[Any]) -> dict[str, str]:
    """Keep the first full recovery linked to the wound, even if the patient is hurt again."""
    waiting: dict[str, str] = {}
    closed: dict[str, str] = {}
    for event in events:
        if event.kind == "medicine_requested":
            waiting[event.primary_actor_id] = event.record_id
        elif event.kind == "adventure_medicine_given":
            for patient_id in event.secondary_actor_ids:
                waiting.pop(patient_id, None)
        elif event.kind == "injury_recovery" and event.summary_key == "events.recovered_from_injuries.summary":
            request_id = waiting.pop(event.primary_actor_id, None)
            if request_id:
                closed[request_id] = event.record_id
    return closed


def spend_dose(ledger: Any, order: MedicineOrder, carrier_id: str, adventure_id: str, tick: int) -> str:
    """Only the donor's parcel in this courier's hands can be administered."""
    key = f"cargo:{adventure_id}:deliver"
    carrier = AssetRef("character", carrier_id)
    receipt = {"kind": "medicine_used", "medicine": order.to_dict(), "quantity": 1, "tick": tick,
               "resource": INGREDIENT, "owner": order.owner.to_dict(), "holder": carrier.to_dict()}
    validate_dose(ledger, key, receipt)
    ledger._spend_carried(key, receipt)
    return key


def validate_dose(ledger: Any, key: str, receipt: dict[str, Any]) -> None:
    order = MedicineOrder.from_dict(receipt.get("medicine", {}))
    shipment, _, action = key.rpartition(":")
    load = ledger.operations.get(f"{shipment}:load", {})
    holder = receipt.get("holder")
    if (not shipment.startswith("cargo:") or action != "deliver" or not isinstance(holder, dict)
            or holder.get("kind") != "character" or holder.get("id") == order.patient_id
            or receipt.get("owner") != order.owner.to_dict() or receipt.get("resource") != INGREDIENT
            or type(receipt.get("quantity")) is not int or receipt["quantity"] != 1
            or load.get("kind") != "stock_transfer" or load.get("resource") != INGREDIENT or load.get("quantity") != 1
            or load.get("new_holder") != holder or load.get("new_owner") != receipt["owner"]
            or load.get("owner") != receipt["owner"] or not load.get("event_id")
            or type(load.get("tick")) is not int or type(receipt.get("tick")) is not int
            or not load["tick"] <= receipt["tick"] <= order.deadline):
        raise ValueError("Medicine receipt requires an on-time shipment of one authorized dose")


def validate_medicine_start(start: Any, records: dict[str, Any], load: dict[str, Any]) -> None:
    params = start.render_params
    order = MedicineOrder.from_dict(params.get("medicine", {}))
    order.require_request(records.get(order.request_id), params.get("destination_id"), start.absolute_day)
    if (start.kind != "adventure_started" or start.record_id != load.get("event_id")
            or order.request_id not in start.cause_event_ids or start.primary_actor_id == order.patient_id
            or start.location_id == params.get("destination_id") or params.get("repair") is not None
            or start.summary_key != "events.medicine_departure.summary" or load.get("resource") != INGREDIENT
            or load.get("quantity") != 1 or load.get("owner") != order.owner.to_dict()):
        raise ValueError("Medicine departure disagrees with the request or collection")


def validate_medicine_history(world: Any, records: dict[str, Any], *, characters: bool) -> None:
    """Evidence survives pruning the resolved adventure and a change of names or residence."""
    treated: set[str] = set()
    visits: set[str] = set()
    for event in records.values():
        if event.kind == "medicine_requested":
            deadline = event.render_params.get("deadline")
            if (type(deadline) is not int or type(event.absolute_day) is not int
                    or not 1 <= event.absolute_day <= deadline
                    or event.render_params.get("injury") not in TREATABLE or not event.primary_actor_id
                    or world.get_location_by_id(event.location_id) is None
                    or (characters and world.get_character_by_id(event.primary_actor_id) is None)):
                raise ValueError("Invalid patient, site or deadline in medicine request")
        elif event.kind in ("adventure_medicine_given", "adventure_medicine_missed"):
            mission = identifier(event.render_params.get("adventure_id"), "medicine mission")
            if mission in visits:
                raise ValueError("A medicine shipment has multiple hand-offs")
            visits.add(mission)
            _validate_hand_off(world, event, records, treated, mission)
        elif event.kind == "adventure_started" and (
                "medicine" in event.render_params or event.summary_key == "events.medicine_departure.summary"):
            mission = identifier(event.render_params.get("adventure_id"), "medicine mission")
            validate_medicine_start(event, records, world.assets.operations.get(f"cargo:{mission}:load", {}))


def _validate_hand_off(world: Any, event: Any, records: dict[str, Any], treated: set[str], mission: str) -> None:
    params = event.render_params
    order = MedicineOrder.from_dict(params.get("medicine", {}))
    load = world.assets.operations.get(f"cargo:{mission}:load", {})
    start = records.get(load.get("event_id"))
    if (not start or start.render_params.get("medicine") != order.to_dict()
            or start.render_params.get("destination_id") != event.location_id
            or start.primary_actor_id != event.primary_actor_id
            or event.secondary_actor_ids != [order.patient_id]
            or type(event.absolute_day) is not int or type(start.absolute_day) is not int
            or order.request_id not in event.cause_event_ids or event.absolute_day < start.absolute_day):
        raise ValueError("Medicine hand-off disagrees with its departure")
    if "medicine_speech" in params:
        speech = params["medicine_speech"]
        if (event.kind != "adventure_medicine_given" or not isinstance(speech, dict)
                or speech.get("origin") != start.location_id):
            raise ValueError("Medicine speech conflicts with its departure")
    if event.kind == "adventure_medicine_given":
        _validate_treatment(world, event, mission, order, treated)
    elif ((event.absolute_day > order.deadline) != (params.get("reason") == "late")
          or params.get("reason") not in ("late", "absent", "recovered", "deceased")
          or params.get("asset_operations")):
        raise ValueError("Invalid missed medicine hand-off")


def _validate_treatment(world: Any, event: Any, mission: str, order: MedicineOrder, treated: set[str]) -> None:
    params = event.render_params
    receipt = world.assets.operations.get(f"cargo:{mission}:deliver", {})
    if (order.request_id in treated or receipt.get("kind") != "medicine_used"
            or receipt.get("event_id") != event.record_id or receipt.get("medicine") != order.to_dict()
            or receipt.get("tick") != event.absolute_day or params.get("before") not in TREATABLE
            or params.get("after") != "none"):
        raise ValueError("Treatment lacks a unique dated medicine receipt")
    treated.add(order.request_id)
