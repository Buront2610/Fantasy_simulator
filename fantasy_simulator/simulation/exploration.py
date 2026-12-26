"""Choose a public find, without reserving the site or drawing the encounter in advance."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from ..adventure import (
    CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY, AdventureRun, exploration_run, generate_adventure_id,
)
from ..adventure.rewards import LABELS, search_targets
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..adventure.schedule import AdventureSchedule
from ..character_model.life_stages import can_depart, life_stages
from .adventure_transaction import restore_start_rng_on_failure
from .adventure_travel import TransportEstimate, estimate_transport
from .choice_estimates import OptionEstimate, estimate_option

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from ..world_location.state import LocationState
    from .engine import Simulator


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


def _plan(
    sim: Simulator, leader: Character, site: LocationState, targets: tuple[str, ...], travel: TransportEstimate,
) -> ExplorationPlan:
    world = sim.world
    seed = world.language_engine.world_definition.site_seed_by_id(site.id)
    language = (seed.language_key if seed else None) or ""
    # Both orders use the same skills. Preview the real arrival choices at today's conditions.
    run = exploration_run(leader, world, site, adventure_id="preview", sought_asset=targets[0])
    tick = sim.elapsed_days + 1
    # Arrival is recorded at the end of a day. The player's order applies on the next tick.
    decision = tick + travel.outbound + 1
    schedule = AdventureSchedule(decision, tick, travel.handling, tick + travel.budget, travel.budget, travel.budget)
    return ExplorationPlan(
        leader.char_id, site.id, sim.elapsed_days, targets, language, leader.known_languages.get(language, 0), travel,
        estimate_option(world, run, schedule, CHOICE_PRESS_ON, decision),
        estimate_option(world, run, schedule, CHOICE_PROCEED_CAUTIOUSLY, decision),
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


def validate_search_dispatches(world: World) -> None:
    """The cache can be depleted in transit. The order at departure cannot change."""
    active = {run.adventure_id: run for run in world.active_adventures}
    if not active:
        return
    orders: dict[str, WorldEventRecord] = {}
    for event in world.event_records:
        if event.kind != "adventure_started" or "search_site_id" not in event.render_params:
            continue
        key = event.render_params.get("adventure_id")
        if not isinstance(key, str) or key not in active:
            continue
        if key in orders:
            raise ValueError("Duplicate exploration order")
        orders[key] = event
    for key, run in active.items():
        _validate_order(run, orders.get(key))


def _validate_order(run: AdventureRun, first: WorldEventRecord | None) -> None:
    sought = run.objective.sought_asset if run.objective else None
    if first is None and sought is None:
        return
    if (first is None or first.summary_key != "events.search_departure.summary" or not isinstance(sought, str)
            or not run.related_event_ids or run.related_event_ids[0] != first.record_id or sought not in LABELS):
        raise ValueError("Missing exploration order")
    params = first.render_params
    if (params.get("player_action") is not True or params.get("adventure_id") != run.adventure_id
            or first.primary_actor_id != run.character_id or first.location_id != run.origin
            or params.get("search_site_id") != run.destination or params.get("resource_key") != sought
            or (run.loot_summary and run.loot_summary != [LABELS[sought]])):
        raise ValueError("Exploration objective conflicts with the dispatch")
