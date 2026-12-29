"""Save-boundary checks tying each shipment to actual ledger transfers."""

from dataclasses import replace
from typing import Any

from ..assets.models import AssetRef
from ..world_event.queries import recent_record, recent_records
from .cargo import return_holder
from .choices import segment_mode
from .constants import CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY
from .medicine import assigned_medicine
from .roadwork import assigned_repair


def validate_cargo_shipments(world: Any) -> None:
    reserved = set()
    patients = set()
    for run in (*world.active_adventures, *world.completed_adventures):
        validate_cargo_shipment(world, run)
        medicine = assigned_medicine(run)
        if medicine is not None:
            if medicine.patient_id in patients:
                raise ValueError("Multiple doses assigned to one patient")
            patients.add(medicine.patient_id)
        repair = assigned_repair(run)
        if repair is not None:
            if repair.route_id in reserved:
                raise ValueError("Road repair has already been assigned")
            reserved.add(repair.route_id)


def validate_cargo_shipment(world: Any, run: Any) -> None:
    """Check a changed manifest while its receipt can still be rolled back."""
    goal = run.objective
    if goal is None or goal.cargo is None:
        return
    goal.validate()
    cargo = goal.cargo
    if run.member_ids != [run.character_id] or cargo.state == "planned":
        raise ValueError("Saved transport must be a dispatched single-carrier shipment")
    expected_resolved = cargo.state in ("returned", "stranded")
    if cargo.state != "delivered" and run.is_resolved != expected_resolved:
        raise ValueError("Cargo state conflicts with adventure resolution")
    courier = AssetRef("character", run.character_id)
    owner = cargo.owner(courier)
    source = owner if cargo.source_kind == "character" else AssetRef("site", run.origin)
    _require_transfer(world, run, "load", owner, source, courier)
    _validate_order(world, run, cargo)
    if cargo.cautious_work and run.state in ("traveling", "waiting_for_choice", "exploring"):
        _validate_survey_schedule(world, run)
    _validate_delivery(world, run, courier)
    if cargo.state == "returned":
        _require_transfer(world, run, "return", owner, courier, return_holder(run, owner))


def _validate_delivery(world: Any, run: Any, courier: AssetRef) -> None:
    cargo = run.objective.cargo
    owner = cargo.owner(courier)
    delivery = world.assets.operations.get(f"cargo:{run.adventure_id}:deliver")
    if cargo.state == "delivered":
        if cargo.medicine is not None:
            if (not delivery or delivery.get("kind") != "medicine_used" or not delivery.get("event_id")
                    or delivery.get("medicine") != cargo.medicine.to_dict()
                    or delivery.get("holder") != courier.to_dict()):
                raise ValueError("Missing or mismatched medicine receipt")
        elif cargo.repair is None:
            _require_transfer(world, run, "deliver", owner, owner, AssetRef("site", run.destination))
        elif (not delivery or delivery.get("kind") != "road_repair" or not delivery.get("event_id")
              or delivery.get("repair") != cargo.repair.to_dict() or delivery.get("owner") != owner.to_dict()):
            raise ValueError("Missing or mismatched road repair receipt")
    elif delivery is not None:
        raise ValueError("Delivery receipt conflicts with shipment state")


def _validate_survey_schedule(world: Any, run: Any) -> None:
    """Only the carrier's recorded approach decision may supersede the signed order."""
    schedule = run.schedule
    expected = run.objective.work_pace
    if run.state == "waiting_for_choice":
        prompt = run.pending_choice
        if prompt is None or prompt.context != "approach" or prompt.default_option != CHOICE_PROCEED_CAUTIOUSLY:
            raise ValueError("Pending work decision disagrees with survey orders")
    if run.state == "exploring":
        for record in recent_records(world.event_records, run.related_event_ids):
            if record.kind != "adventure_choice":
                continue
            params = record.render_params
            chosen = params.get("selected_option")
            if (params.get("adventure_id") != run.adventure_id or params.get("choice_context") != "approach"
                    or params.get("default_option") != CHOICE_PROCEED_CAUTIOUSLY
                    or chosen not in (CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY)):
                raise ValueError("Invalid decision on surveyed work")
            expected = segment_mode(chosen)
    if schedule is None or schedule.segment_mode != expected:
        raise ValueError("Work pace disagrees with survey orders")
    if run.state != "traveling":
        planned = replace(schedule)
        planned.plan_next(run.state, schedule.last_tick)
        if schedule.next_step_tick != planned.next_step_tick:
            raise ValueError("Working time disagrees with survey orders")


def _validate_order(world: Any, run: Any, cargo: Any) -> None:
    load = world.assets.operations[f"cargo:{run.adventure_id}:load"]
    record = recent_record(world.event_records, load["event_id"])
    order = cargo.repair
    if (record is None or record.kind != "adventure_started" or record.primary_actor_id != run.character_id
            or record.location_id != run.origin or record.render_params.get("survey_id") != cargo.survey_id
            or record.render_params.get("medicine") != (cargo.medicine.to_dict() if cargo.medicine else None)
            or record.render_params.get("cautious_work", False) is not cargo.cautious_work
            or record.render_params.get("repair") != (order.to_dict() if order is not None else None)):
        raise ValueError("Shipment disagrees with its original authorization")
    if cargo.medicine is not None:
        if cargo.state == "in_transit":
            holder = AssetRef("character", run.character_id)
            if world.assets.stocks.get((cargo.resource, cargo.medicine.owner, holder), 0) < cargo.quantity:
                raise ValueError("Courier no longer holds the entrusted dose")
        request = recent_record(world.event_records, cargo.medicine.request_id)
        cargo.medicine.require_request(request, run.destination, load["tick"])
        if record.render_params.get("destination_id") != run.destination:
            raise ValueError("Medicine destination changed")
    if order is None:
        if run.origin == run.destination:
            raise ValueError("A deposit requires a distinct destination")
        return
    _validate_repair_order(world, run, record, order)


def _validate_repair_order(world: Any, run: Any, record: Any, order: Any) -> None:
    if order.destination != run.destination or not any(
        route.route_id == order.route_id and route.other_end(run.destination) == order.other_end
        for route in world.get_routes_for_site(run.destination)
    ):
        raise ValueError("Road repair has invalid route endpoints")
    if order.closure_event_id is not None:
        closure = recent_record(world.event_records, order.closure_event_id)
        if (closure is None or closure.kind != "route_blocked" or closure.record_id not in record.cause_event_ids
                or closure.render_params.get("route_id") != order.route_id):
            raise ValueError("Road repair refers to an unknown closure")


def _require_transfer(world: Any, run: Any, action: str, owner: AssetRef,
                      source: AssetRef, target: AssetRef) -> None:
    cargo = run.objective.cargo
    op = world.assets.operations.get(f"cargo:{run.adventure_id}:{action}", {})
    expected = {"kind": "stock_transfer", "resource": cargo.resource, "quantity": cargo.quantity,
                "owner": owner.to_dict(), "holder": source.to_dict(),
                "new_owner": owner.to_dict(), "new_holder": target.to_dict()}
    if any(op.get(key) != value for key, value in expected.items()) or not op.get("event_id"):
        raise ValueError("Shipment disagrees with its canonical stock transfer")
