"""Resolve exploration in the same closed draft as its hazard and itinerary."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple

from ..i18n import tr, tr_term
from .constants import CHOICE_PRESS_ON, CHOICE_WITHDRAW
from .policy import AdventurePolicyEngine
from .protocols import AdventureRunLike
from .results import AdventureFactKind, AdventureStepResult, step_fact_result
from .rewards import LABELS, find_discovery, search_targets

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from . import AdventureRun


class PriorDiscovery(NamedTuple):
    record_id: str
    finder_id: str
    name: str


def prior_discovery(world: World, run: AdventureRun) -> PriorDiscovery | None:
    """Identify the first finder of this exact copy, even if it has changed hands."""
    if (not run.objective or run.objective.sought_asset != "lore_fragment"
            or run.state not in ("traveling", "exploring")):
        return None
    item = world.assets.artifacts.get(f"artifact:{run.destination}:lore")
    if not item or item.owner is None or len(item.history) < 2:
        return None
    key = item.history[1]  # The first entry is the cache receipt.
    receipt = world.assets.operations[key]
    if receipt.get("reason") != "discovered" or not receipt.get("event_id"):
        return None
    event = world.get_event_by_id(receipt["event_id"])
    holder = receipt["new_holder"]
    if (not event or event.kind != "adventure_discovery" or event.location_id != run.destination
            or key not in event.render_params.get("asset_operations", [])
            or holder["kind"] != "character"
            or holder["id"] not in (event.primary_actor_id, *event.secondary_actor_ids)):
        return None
    actor = world.get_character_by_id(holder["id"])
    return PriorDiscovery(event.record_id, actor.char_id, actor.name) if actor else None


def check_supply_at_site(world: World, run: AdventureRunLike, destination_name: str) -> AdventureStepResult | None:
    """Recheck on arrival and after waiting to search. Another party may have arrived first."""
    goal = run.objective
    if (run.state not in ("traveling", "exploring") or not goal or not goal.sought_asset
            or goal.sought_asset in search_targets(world.assets, run.destination)):
        return None
    goal.status, goal.reason = "invalidated", "depleted"
    run.steps_taken += 1
    run.state = "returning"
    params = {"name": run.character_name, "destination": destination_name,
              "resource_key": goal.sought_asset, "resource": tr(f"assets.kind_{goal.sought_asset}")}
    discovery: PriorDiscovery | None = getattr(world, "prior_discovery", None)
    key = "summary_search_depleted"
    if discovery:
        params.update(finder=discovery.name, finder_id=discovery.finder_id)
        key = "summary_search_preceded"
    text = tr(key, **params)
    run._record(text, text)
    result = step_fact_result(run, "adventure_scouted", key, params)
    if not discovery:
        return result
    fact, = result.facts
    return replace(result, facts=(replace(fact, cause_event_ids=(*fact.cause_event_ids, discovery.record_id)),))


def search_site(
    world: World, run: AdventureRunLike, members: list[Character], rng: Any, destination_name: str, choice_cls: type,
) -> AdventureStepResult:
    policy = AdventurePolicyEngine(run)
    kind: AdventureFactKind
    discovery, asset_details = None, {}
    loot_chance = policy.compute_loot_chance(members)
    reward = find_discovery(world, run, members, rng) if rng.random() < loot_chance else None
    if reward is not None:
        discovery, asset_details = reward.label, reward.details
        run.loot_summary.append(discovery)
        kind, summary_key = "adventure_discovery", "summary_adventure_discovery"
        summary = tr("summary_adventure_discovery", name=run.character_name, destination=destination_name)
        detail = tr(
            "detail_adventure_discovery",
            name=run.character_name,
            discovery=tr_term(discovery),
            destination=destination_name,
        )
        run._record(summary, detail)
    else:
        kind, summary_key = "adventure_scouted", "summary_adventure_scouting"
        summary = tr("summary_adventure_scouting", name=run.character_name, destination=destination_name)
        detail = tr("detail_adventure_scouting", name=run.character_name, destination=destination_name)
        run._record(summary, detail)

    found_request = reward and run.objective and run.objective.sought_asset
    if not found_request and run.pending_choice is None and rng.random() < 0.40:
        run.pending_choice = choice_cls(
            prompt=tr("choice_press_deeper", name=run.character_name, destination=destination_name),
            options=[CHOICE_PRESS_ON, CHOICE_WITHDRAW],
            default_option=policy.default_option_for_context("depth"),
            context="depth",
        )
        run.state = "waiting_for_choice"
        run.detail_log.append(tr("detail_paused_to_delve", name=run.character_name))
    else:
        run.state = "returning"
    return step_fact_result(
        run, kind, summary_key,
        {"name": run.character_name, "destination": destination_name,
         "discovery": discovery, **asset_details}, severity=2,
    )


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
