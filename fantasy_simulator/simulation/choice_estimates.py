"""Read-only consequences at current conditions, with no hazard or loot draws."""

from __future__ import annotations

from copy import copy
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any

from ..adventure.choices import default_reason_key, segment_mode
from ..adventure.constants import CHOICE_RETREAT, CHOICE_WITHDRAW
from ..adventure.policy import AdventurePolicyEngine, hazard_threshold
from ..adventure.roles import capability
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..adventure.schedule import AdventureSchedule, PACE_DURATION
from ..i18n import tr
from .adventure_travel import _leg_days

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
    pace, scout = 1.0, 0.0
    if run.objective is not None:
        members = AdventurePolicyEngine(run).party_members(world)
        pace = PACE_DURATION[run.objective.pace]
        scout = capability(members, "scout").score
    return sum(_leg_days(leg, schedule.route_days, pace, scout) for leg in path)


def estimate_option(
    world: World, run: AdventureRun, schedule: AdventureSchedule, option: str, tick: int,
) -> OptionEstimate:
    count = len(run.member_ids)
    limit = schedule.limit_at(tick, count)
    if limit or option in (CHOICE_RETREAT, CHOICE_WITHDRAW):
        days = _return_days(world, run, schedule)
        if days is None:
            return OptionEstimate("wait", None, None, None, "route")
        return OptionEstimate("home", days, count * days, schedule.remaining_provisions(tick + days, count), limit)

    scheduled = replace(schedule, segment_mode=segment_mode(option))
    scheduled.plan_next("exploring", tick)
    due = scheduled.next_step_tick
    limit = scheduled.limit_at(due, count)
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


def choice_advice(world: World, run: AdventureRun, tick: int) -> dict[str, Any]:
    pending = run.pending_choice
    if pending is None:
        return {}
    reason = default_reason_key(run)
    effects, estimates = {}, {}
    if run.schedule is not None:
        kind = "effect" if run.objective is None or run.objective.purpose == "explore" else "mission"
        for option in pending.options:
            effects[option] = tr(f"adventure.{kind}_{option}")
            estimates[option] = asdict(estimate_option(world, run, run.schedule, option, tick))
    return {"default_reason_key": reason, "default_reason": tr(reason),
            "option_effects": effects, "option_estimates": estimates}
