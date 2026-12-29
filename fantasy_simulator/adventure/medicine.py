"""Collection and bedside hand-off run inside the existing adventure transaction."""

from dataclasses import replace
from typing import Any

from ..assets.medicine import MedicineOrder, TREATABLE, healed_requests, spend_dose
from ..i18n import tr
from .results import AdventureStepResult, step_fact_result


def assigned_medicine(run: Any) -> MedicineOrder | None:
    cargo = run.objective.cargo if run.objective else None
    return cargo.medicine if cargo and cargo.state == "in_transit" else None


def patient_problem(patient: Any, presence: str | None, destination: str, tick: int, deadline: int) -> str | None:
    if tick > deadline:
        return "late"
    if not patient.alive:
        return "deceased"
    if patient.active_adventure_id is not None or presence != destination:
        return "absent"
    if patient.injury_status not in TREATABLE:
        return "recovered"
    return None


def require_collection(world: Any, run: Any, tick: int) -> None:
    order = run.objective.cargo.medicine
    order.require_request(world.get_event_by_id(order.request_id), run.destination, tick)
    patient = world.get_character_by_id(order.patient_id)
    donor = world.get_character_by_id(order.donor_id)
    if (donor is None or not donor.alive or donor.active_adventure_id
            or world.character_presence_location_id(donor) != run.origin):
        raise ValueError("The owner must be present to entrust a dose")
    presence = world.character_presence_location_id(patient) if patient else None
    if (not patient or order.request_id in healed_requests(world.event_records)
            or patient_problem(patient, presence, run.destination, tick, order.deadline)):
        raise ValueError("The patient is unavailable or no longer needs treatment")
    if any(other.patient_id == order.patient_id for active in world.active_adventures
           if (other := assigned_medicine(active))):
        raise ValueError("A dose is already on its way to this patient")
    if any(op["kind"] == "medicine_used" and op["medicine"]["request_id"] == order.request_id
           for op in world.assets.operations.values()):
        raise ValueError("The requested dose has already been used")


def give_medicine(world: Any, run: Any) -> AdventureStepResult:
    goal = run.objective
    order = goal.cargo.medicine
    patient = world.get_character_by_id(order.patient_id)
    reason = patient_problem(patient, world.presence[order.patient_id], run.destination, world.tick, order.deadline)
    if not reason and world.patient_recovered:
        reason = "recovered"
    params: dict[str, Any] = dict(name=run.character_name, patient=patient.name, medicine=order.to_dict(),
                                  destination=world.location_name(run.destination), deadline=order.deadline,
                                  cause_event_id=order.request_id, before=patient.injury_status)
    run.state, run.pending_choice = "returning", None
    if reason:
        goal.status = "failed"
        result = step_fact_result(run, "adventure_medicine_missed", f"summary_medicine_{reason}",
                                  {**params, "reason": reason}, severity=2)
    else:
        operation = spend_dose(world.assets, order, run.character_id, run.adventure_id, world.tick)
        params.update(world.medicine_speech)
        patient.injury_status = "none"
        goal.cargo.state, goal.status = "delivered", "completed"
        result = step_fact_result(run, "adventure_medicine_given", "summary_medicine_given",
                                  {**params, "after": patient.injury_status, "asset_operations": [operation]},
                                  severity=3)
        patient.add_history(tr("history_adventure_detail", year=world.year, detail=result.facts[0].description))
    fact = result.facts[0]
    run._record(fact.description, fact.description)
    return replace(result, facts=(replace(fact, secondary_actor_ids=(order.patient_id,)),))
