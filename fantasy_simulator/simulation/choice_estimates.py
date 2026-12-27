"""Read-only consequences at current conditions, with no hazard or loot draws."""

from __future__ import annotations

from copy import copy
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any

from ..adventure.choices import default_reason_key, segment_mode
from ..adventure.constants import CHOICE_PRESS_ON, CHOICE_RETREAT, CHOICE_WITHDRAW
from ..adventure.policy import AdventurePolicyEngine, hazard_threshold
from ..adventure.rewards import search_targets
from ..adventure.roadwork import is_local_repair
from ..adventure.routing import capture_travel_network, leg_is_passable, shortest_itinerary
from ..adventure.schedule import AdventureSchedule
from ..i18n import tr
from .adventure_travel import TransportEstimate, party_travel_days

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..world import World


@dataclass(frozen=True)
class OptionEstimate:
    action: str
    days: int | None
    person_days: int | None
    remaining: int | None
    limit: str | None
    hazard_percent: float | None = None
    discovery_percent: float | None = None


def _return_days(world: World, run: AdventureRun, schedule: AdventureSchedule) -> int | None:
    if run.itinerary is None:
        return schedule.interval_days
    path = shortest_itinerary(capture_travel_network(world), run.itinerary.current_site_id, run.origin)
    if path is None:
        return None
    if not path:
        return 1
    members = AdventurePolicyEngine(run).party_members(world) if run.objective else []
    return party_travel_days(run, members, schedule.route_days, path)


def first_work_estimate(
    world: World, run: AdventureRun, travel: TransportEstimate, tick: int, option: str | None,
) -> OptionEstimate:
    """An uninterrupted arrival starts work that day. A decision takes the next tick."""
    start = tick + travel.approach_days + int(option is not None)
    schedule = AdventureSchedule(start, tick, travel.handling, tick + travel.budget, travel.budget, travel.budget)
    if run.objective is not None:
        schedule.segment_mode = run.objective.work_pace
    return estimate_option(world, run, schedule, option, start)


def estimate_option(
    world: World, run: AdventureRun, schedule: AdventureSchedule, option: str | None, tick: int,
) -> OptionEstimate:
    count = len(run.member_ids)
    limit = schedule.limit_at(tick, count)
    if limit or option in (CHOICE_RETREAT, CHOICE_WITHDRAW):
        days = _return_days(world, run, schedule)
        if days is None:
            return OptionEstimate("wait", None, None, None, "route")
        action = "cleanup" if is_local_repair(run) else "home"
        return OptionEstimate(action, days, count * days, schedule.remaining_provisions(tick + days, count), limit)

    scheduled = replace(schedule, segment_mode=segment_mode(option) if option is not None else schedule.segment_mode)
    scheduled.plan_next("exploring", tick)
    due = scheduled.next_step_tick
    limit = scheduled.limit_at(due, count)
    if (not limit and run.objective and run.objective.sought_asset
            and run.objective.sought_asset not in search_targets(world.assets, run.destination)):
        limit = "depleted"
    draft = copy(run)
    draft.schedule = scheduled
    draft.supply_state = scheduled.supply_state_at(due, count)
    policy = AdventurePolicyEngine(draft)
    members = policy.party_members(world)
    if not limit and (run.is_party or run.objective is not None) and policy.should_auto_retreat(members):
        limit = "policy"
    hazard = None if limit else round(100 * hazard_threshold(policy.compute_injury_chance(members)), 1)
    discovery = None
    if not limit and run.objective and run.objective.sought_asset:
        discovery = round(100 * policy.compute_loot_chance(members), 1)
    return OptionEstimate("work", due - tick, count * (due - tick), scheduled.remaining_provisions(due, count),
                          limit, hazard, discovery)


def _next_attempt(world: World, run: AdventureRun, tick: int) -> int | None:
    """Use the committed leg, then the actual open network. No hazard or discovery draws."""
    schedule = run.schedule
    if not schedule or not run.objective or run.objective.status != "active":
        return None
    if run.state == "exploring":
        due = max(tick, schedule.next_step_tick)
        return None if schedule.limit_at(due, len(run.member_ids)) else due

    if run.state == "traveling":
        route = run.itinerary
        if not route or not route.active_leg or route.arrival_tick is None:
            return None
        network = capture_travel_network(world)
        if not leg_is_passable(network, route.active_leg):
            return None
        rest = shortest_itinerary(network, route.active_leg.destination, run.destination)
        if rest is None:
            return None
        members = AdventurePolicyEngine(run).party_members(world)
        # A directed search pauses at arrival. The order is processed the next day.
        tick = max(tick, route.arrival_tick) + party_travel_days(run, members, schedule.route_days, rest) + 1
    elif not run.pending_choice or CHOICE_PRESS_ON not in run.pending_choice.options:
        return None
    forecast = estimate_option(world, run, schedule, CHOICE_PRESS_ON, tick)
    if forecast.limit or forecast.action != "work" or forecast.days is None:
        return None
    return tick + forecast.days


def _competing_searches(
    world: World, run: AdventureRun, tick: int, estimates: dict[str, Any],
) -> list[dict[str, Any]]:
    # A native fragment is unique. A deposit of silver can supply multiple parties.
    if not run.objective or run.objective.sought_asset != "lore_fragment":
        return []
    attempts = {option: tick + e["days"] for option, e in estimates.items()
                if e["action"] == "work" and not e["limit"] and e["days"] is not None}
    if not attempts:
        return []
    rivals = []
    for other in world.active_adventures:
        if (other.adventure_id == run.adventure_id or other.destination != run.destination
                or not other.objective or other.objective.sought_asset != run.objective.sought_asset):
            continue
        due = _next_attempt(world, other, tick)
        if due is not None:
            rivals.append({
                "adventure_id": other.adventure_id, "character_id": other.character_id,
                "character_name": other.character_name, "earliest_days": due - tick + 1,
                "confirmed": other.state == "exploring",
                "earlier_options": [key for key, day in attempts.items() if day < due],
                "same_day_options": [key for key, day in attempts.items() if day == due],
            })
    return sorted(rivals, key=lambda other: (other["earliest_days"], other["adventure_id"]))


def choice_advice(world: World, run: AdventureRun, tick: int) -> dict[str, Any]:
    pending = run.pending_choice
    if pending is None:
        return {}
    reason = default_reason_key(run)
    effects, estimates = {}, {}
    if run.schedule is not None:
        kind = "effect" if run.objective is None or run.objective.purpose == "explore" else "mission"
        for option in pending.options:
            if option == CHOICE_RETREAT and is_local_repair(run):
                effects[option] = tr("repair.local_retreat")
            else:
                effects[option] = tr(f"adventure.{kind}_{option}")
            estimates[option] = asdict(estimate_option(world, run, run.schedule, option, tick))
    rivals = _competing_searches(world, run, tick, estimates)
    return {"default_reason_key": reason, "default_reason": tr(reason),
            "option_effects": effects, "option_estimates": estimates,
            **({"competing_searches": rivals} if rivals else {})}
