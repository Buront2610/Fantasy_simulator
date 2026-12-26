"""Explicit player-requested shipment of an owner's existing resources."""

from typing import Any

from ..adventure import AdventureRun, generate_adventure_id
from ..adventure.cargo_model import CargoLoad
from ..adventure.objective import AdventureObjective
from ..assets.roadwork import RepairOrder
from .adventure_transaction import restore_start_rng_on_failure


@restore_start_rng_on_failure
def start_transport(sim: Any, carrier_id: str, destination: str, resource: str, quantity: int,
                    *, source_kind: str = "character", repair: RepairOrder | None = None,
                    survey_id: str | None = None) -> AdventureRun:
    if sim.adventure_steps_per_year <= 0:
        raise ValueError("Adventure progression is disabled")
    carrier = sim.world.get_character_by_id(carrier_id)
    location = sim.world.get_location_by_id(destination)
    if carrier is None or location is None:
        raise ValueError("Unknown carrier or delivery destination")
    cargo = CargoLoad(resource, quantity, source_kind, repair=repair, survey_id=survey_id)
    cargo.validate()
    goal = AdventureObjective(purpose="transport", cargo=cargo)
    if repair is not None:
        goal.evidence_event_id = repair.closure_event_id
    run = AdventureRun(carrier.char_id, carrier.name, carrier.location_id, destination, sim.world.year,
                       adventure_id=generate_adventure_id(sim.id_rng), danger_level=location.danger,
                       objective=goal)
    sim._commit_adventure_start(run, [carrier])
    return run
