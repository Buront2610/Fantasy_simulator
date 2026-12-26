"""Choose a public find, without reserving the site or drawing the encounter in advance."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from ..adventure import (
    CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY, AdventureRun, exploration_run, generate_adventure_id,
)
from ..adventure.rewards import search_targets
from ..adventure.roadwork import recorded_closures
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..character_model.life_stages import can_depart, life_stages
from ..simulation.adventure_transaction import restore_start_rng_on_failure
from ..simulation.adventure_travel import TransportEstimate, estimate_transport
from ..simulation.choice_estimates import OptionEstimate, first_work_estimate

if TYPE_CHECKING:
    from ..character import Character
    from ..world_location.state import LocationState
    from ..simulation.engine import Simulator


@dataclass(frozen=True)
class ExplorationPlan:
    leader_id: str
    destination: str
    elapsed_days: int
    targets: tuple[str, ...]
    language_key: str
    proficiency: int
    travel: TransportEstimate
    swift: OptionEstimate
    cautious: OptionEstimate

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "travel": self.travel.to_dict(), "targets": list(self.targets)}


def exploration_leaders(sim: Simulator) -> list[Character]:
    if sim.adventure_steps_per_year <= 0 or sim.get_pending_adventure_choices():
        return []
    leaders = []
    for actor in sim.world.characters:
        if not actor.alive or actor.injury_status != "none" or actor.active_adventure_id:
            continue
        stages = life_stages(actor, sim.world)
        if (stages.enabled or stages.mature(actor.age)) and can_depart(actor, sim.world, leader=True):
            leaders.append(actor)
    return leaders


def exploration_options(sim: Simulator, leader_id: str) -> list[ExplorationPlan]:
    leader = next((actor for actor in exploration_leaders(sim) if actor.char_id == leader_id), None)
    if not leader:
        return []
    world = sim.world
    network = capture_travel_network(world)
    plans = []
    for site in world.grid.values():
        if site.id == leader.location_id or site.region_type not in ("forest", "mountain", "dungeon"):
            continue
        targets = search_targets(world.assets, site.id)
        if not targets or not shortest_itinerary(network, leader.location_id, site.id):
            continue
        if not shortest_itinerary(network, site.id, leader.location_id):
            continue
        travel = estimate_transport(world, leader, site.id, sim._adventure_interval(), network=network,
                                    purpose="explore")
        plans.append(_plan(sim, leader, site, targets, travel))
    return sorted(plans, key=lambda plan: (plan.travel.outbound, plan.destination))


def closure_reports(sim: Simulator, plans: list[ExplorationPlan]) -> dict[str, list[dict[str, Any]]]:
    """Public history only. Do not open a cache or predict a reading to recommend a site."""
    reports: dict[str, list[dict[str, Any]]] = {}
    for plan in plans:
        if not plan.language_key or "lore_fragment" not in plan.targets:
            continue
        for order in recorded_closures(sim.world, plan.destination):
            event = sim.world.get_event_by_id(order.closure_event_id) if order.closure_event_id else None
            if event and event.visibility == "public" and event.year > 0:
                reports.setdefault(plan.destination, []).append({
                    "route_id": order.route_id, "closure_event_id": event.record_id, "destination": order.destination,
                    "year": event.year, "month": event.month, "day": event.day,
                })
    return reports


def _plan(
    sim: Simulator, leader: Character, site: LocationState, targets: tuple[str, ...], travel: TransportEstimate,
) -> ExplorationPlan:
    world = sim.world
    seed = world.language_engine.world_definition.site_seed_by_id(site.id)
    language = (seed.language_key if seed else None) or ""
    # Both orders use the same skills. Preview the real arrival choices at today's conditions.
    run = exploration_run(leader, world, site, adventure_id="preview", sought_asset=targets[0])
    tick = sim.elapsed_days + 1
    return ExplorationPlan(
        leader.char_id, site.id, sim.elapsed_days, targets, language, leader.known_languages.get(language, 0), travel,
        first_work_estimate(world, run, travel, tick, CHOICE_PRESS_ON),
        first_work_estimate(world, run, travel, tick, CHOICE_PROCEED_CAUTIOUSLY),
    )


@restore_start_rng_on_failure
def start_exploration(sim: Simulator, plan: ExplorationPlan, target: str) -> AdventureRun:
    if (not isinstance(plan, ExplorationPlan) or target not in plan.targets
            or plan not in exploration_options(sim, plan.leader_id)):
        raise ValueError("Unknown or stale exploration plan")
    leader = sim.world.get_character_by_id(plan.leader_id)
    site = sim.world.get_location_by_id(plan.destination)
    if leader is None or site is None:
        raise ValueError("Missing expedition leader or destination")
    run = exploration_run(leader, sim.world, site, adventure_id=generate_adventure_id(sim.id_rng), sought_asset=target)
    sim._commit_adventure_start(run, [leader], requested=True)
    return run
