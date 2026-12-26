"""Explicit player-requested shipment of an owner's existing resources."""

from typing import Any

from ..adventure import AdventureRun, generate_adventure_id
from ..adventure.cargo_model import CargoLoad
from ..adventure.objective import AdventureObjective
from ..assets.roadwork import RepairOrder
from ..i18n import tr
from .adventure_transaction import restore_start_rng_on_failure


@restore_start_rng_on_failure
def start_transport(sim: Any, carrier_id: str, destination: str, resource: str, quantity: int,
                    *, source_kind: str = "character", repair: RepairOrder | None = None) -> AdventureRun:
    if sim.adventure_steps_per_year <= 0:
        raise ValueError("Adventure progression is disabled")
    carrier = sim.world.get_character_by_id(carrier_id)
    location = sim.world.get_location_by_id(destination)
    if carrier is None or location is None:
        raise ValueError("Unknown carrier or delivery destination")
    cargo = CargoLoad(resource, quantity, source_kind, repair=repair)
    cargo.validate()
    goal = AdventureObjective(purpose="transport", cargo=cargo)
    if repair is None:
        summary = tr("cargo.departure", name=carrier.name, resource=tr(f"assets.kind_{resource}"),
                     quantity=quantity, destination=sim.world.location_name(destination))
    else:
        goal.evidence_event_id = repair.closure_event_id
        summary = tr("repair.departure", name=carrier.name, quantity=quantity,
                     destination=sim.world.location_name(destination), other=sim.world.location_name(repair.other_end))
    run = AdventureRun(carrier.char_id, carrier.name, carrier.location_id, destination, sim.world.year,
                       adventure_id=generate_adventure_id(sim.id_rng), danger_level=location.danger,
                       objective=goal, summary_log=[summary])
    sim._commit_adventure_start(run, [carrier])
    return run
