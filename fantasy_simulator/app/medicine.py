"""A doctor's request, real supplies and mutually exclusive ways to answer it."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from ..adventure.cargo_model import CargoLoad
from ..adventure.medicine import assigned_medicine, patient_problem
from ..adventure.roadwork import available_repairs
from ..adventure.itinerary import TravelLeg
from ..adventure.routing import capture_travel_network, with_reopened_road
from ..assets.medicine import INGREDIENT, MedicineOrder, healed_requests
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..character_model.life_stages import can_depart
from ..i18n import tr
from ..simulation.adventure_travel import TransportEstimate, estimate_transport
from ..simulation.cargo_dispatch import cargo_run
from ..simulation.choice_estimates import first_work_estimate
from .transport_plans import cargo_options

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..character import Character
    from ..world import World
    from ..simulation.engine import Simulator
    from ..world_event.models import WorldEventRecord


def _requested(sim: Simulator) -> set[str]:
    """A deadline belongs to a wound. Requesting again must not reset that deadline."""
    world = sim.world
    closed = set(healed_requests(world.event_records))
    closed.update(op["medicine"]["request_id"] for op in world.assets.operations.values()
                  if op["kind"] == "medicine_used")
    patients = {e.primary_actor_id for e in world.get_events_by_kind("medicine_requested")
                if e.primary_actor_id and e.record_id not in closed}
    patients.update(order.patient_id for run in world.active_adventures if (order := assigned_medicine(run)))
    return patients


def request_medicine(sim: Simulator, patient_id: str, days: int) -> WorldEventRecord:
    """The deadline includes the day of the request and the last day of treatment."""
    world = sim.world
    patient = world.get_character_by_id(patient_id)
    if not patient or type(days) is not int or days <= 0:
        raise ValueError("A medicine request needs a patient and a positive number of days")
    site = world.character_presence_location_id(patient)
    deadline = sim.elapsed_days + days
    if not site or patient_problem(patient, site, site, sim.elapsed_days + 1, deadline):
        raise ValueError("Only a stationary injured patient may request medicine")
    if patient_id in _requested(sim):
        raise ValueError("A request already exists for this injury")
    params = dict(patient=patient.name, destination=world.location_name(site), deadline=deadline,
                  injury=patient.injury_status)
    key = "events.medicine_requested.summary"
    record = sim._record_world_event(tr(key, **params), kind="medicine_requested", location_id=site,
                                     primary_actor_id=patient_id, severity=2, summary_key=key, render_params=params)
    sim.state_revision += 1
    return record


def medicine_status(sim: Simulator, request: WorldEventRecord) -> str:
    world = sim.world
    if any(op["kind"] == "medicine_used" and op["medicine"]["request_id"] == request.record_id
           for op in world.assets.operations.values()):
        return "given"
    if any(order.request_id == request.record_id for run in world.active_adventures
           if (order := assigned_medicine(run))):
        return "traveling"
    if request.record_id in healed_requests(world.event_records):
        return "recovered"
    patient = world.get_character_by_id(request.primary_actor_id or "")
    if not patient or not request.location_id:
        raise ValueError("Unknown medicine patient or site")
    return patient_problem(patient, world.character_presence_location_id(patient), request.location_id,
                           sim.elapsed_days + 1, request.render_params["deadline"]) or "open"


@dataclass(frozen=True)
class MedicinePlan:
    order: MedicineOrder
    source_kind: str
    carrier_id: str
    destination: str
    travel: TransportEstimate
    today: int
    repair: RepairOrder | None = None
    builder_id: str = ""
    silver_source: str = ""
    repair_days: int = 0

    @property
    def arrival(self) -> int:
        return self.today - 1 + self.repair_days + self.travel.objective_day


def _repair_plans(
    sim: Simulator, donor: Character, source: str, order: MedicineOrder, target: str,
    available: list[tuple[Any, str, str, int]],
) -> list[MedicinePlan]:
    world, today, origin = sim.world, sim.elapsed_days + 1, donor.location_id
    plans = []
    for repair in available_repairs(world, [origin]):
        if repair.other_end != target:
            continue
        for builder, stock, depot, amount in available:
            if (stock != "moon_silver" or amount < ROAD_SILVER or builder.location_id != origin
                    or builder.char_id == donor.char_id):
                continue
            job = sim.preview_road_repair(builder, repair)
            edge = next(r for r in world.get_routes_for_site(origin) if r.route_id == repair.route_id)
            leg = TravelLeg(origin, target, edge.distance * edge.base_cost, edge.route_id)
            opened = with_reopened_road(capture_travel_network(world), leg)
            travel = estimate_transport(world, donor, target, sim._transport_interval(), network=opened)
            plans.append(MedicinePlan(order, source, donor.char_id, target, travel, today, repair,
                                      builder.char_id, depot, job.opening_day()))
    return plans


def _couriers(world: World, origin: str) -> list[Character]:
    return [actor for actor in world.characters
            if actor.location_id == origin and actor.alive and not actor.active_adventure_id
            and actor.injury_status == "none" and can_depart(actor, world, leader=True, purpose="transport")]


def _delivery_plans(
    sim: Simulator, donor: Character, source: str, order: MedicineOrder, target: str,
) -> list[MedicinePlan]:
    world, today, origin = sim.world, sim.elapsed_days + 1, donor.location_id
    plans = []
    if target in world.reachable_location_ids(origin):
        for actor in _couriers(world, origin):
            travel = sim.estimate_cargo_transport(actor.char_id, target)
            standard = MedicinePlan(order, source, actor.char_id, target, travel, today)
            plans.append(standard)
            if actor is donor and standard.arrival > order.deadline:
                swift = estimate_transport(world, donor, target, sim._transport_interval(), swift=True)
                if swift.objective_day < travel.objective_day:
                    plans.append(replace(standard, order=replace(order, swift=True), travel=swift))
    return plans


def medicine_plans(sim: Simulator, request_id: str) -> list[MedicinePlan]:
    """Quote the routes now and after an actual funded local repair, without reserving either."""
    world = sim.world
    request = world.get_event_by_id(request_id)
    if not request or request.kind != "medicine_requested" or not request.location_id or not request.primary_actor_id:
        raise ValueError("Unknown medicine request")
    if sim.adventure_steps_per_year <= 0 or medicine_status(sim, request) != "open":
        return []
    target = request.location_id
    available = cargo_options(world)
    plans: list[MedicinePlan] = []
    for donor, resource, source, _ in available:
        origin = donor.location_id
        if resource != INGREDIENT or origin == target:
            continue
        order = MedicineOrder(request_id, request.primary_actor_id, donor.char_id, request.render_params["deadline"])
        plans.extend(_delivery_plans(sim, donor, source, order, target))
        plans.extend(_repair_plans(sim, donor, source, order, target, available))
    return sorted(plans, key=lambda plan: (plan.arrival > plan.order.deadline, plan.repair is None,
                                           plan.carrier_id != plan.order.donor_id, plan.arrival,
                                           plan.order.donor_id, plan.carrier_id))


def medicine_hazard(sim: Simulator, plan: MedicinePlan) -> float | None:
    """Threshold of a mishap during uninterrupted work, not the probability of missing the deadline."""
    if plan.repair:
        carrier = sim.world.get_character_by_id(plan.builder_id)
        if not carrier:
            raise ValueError("Missing repair worker")
        cargo = CargoLoad("moon_silver", ROAD_SILVER, plan.silver_source, repair=plan.repair)
        travel = sim.preview_road_repair(carrier, plan.repair).transport
        target = sim.world.get_location_by_id(plan.repair.destination)
    else:
        carrier = sim.world.get_character_by_id(plan.carrier_id)
        cargo = CargoLoad(INGREDIENT, 1, plan.source_kind, medicine=plan.order)
        travel = plan.travel
        target = sim.world.get_location_by_id(plan.destination)
    if not carrier or not target:
        raise ValueError("The carrier or destination no longer exists")
    run = cargo_run(carrier, target, sim.world.year, cargo, adventure_id="preview")
    return first_work_estimate(sim.world, run, travel, plan.today, None).hazard_percent


def prospective_patients(sim: Simulator) -> list[Character]:
    """Only invite an explicit request where another town has a private supply."""
    if sim.adventure_steps_per_year <= 0:
        return []
    world = sim.world
    donors = {owner.location_id for owner, material, _, _ in cargo_options(world) if material == INGREDIENT}
    if not donors:
        return []
    requested, today = _requested(sim), sim.elapsed_days + 1
    return [c for c in world.characters if c.char_id not in requested and donors - {c.location_id}
            and not patient_problem(c, world.character_presence_location_id(c), c.location_id, today, today)]


def start_medicine_plan(sim: Simulator, plan: MedicinePlan) -> AdventureRun:
    """A repair starts only a repair. A courier must still be available once the road opens."""
    if plan not in medicine_plans(sim, plan.order.request_id):
        raise ValueError("The medicine offer is no longer current")
    if plan.repair:
        return sim.start_cargo_transport(plan.builder_id, plan.repair.destination, "moon_silver", ROAD_SILVER,
                                         source_kind=plan.silver_source, repair=plan.repair)
    return sim.start_cargo_transport(plan.carrier_id, plan.destination, INGREDIENT, 1, source_kind=plan.source_kind,
                                     medicine=plan.order)
