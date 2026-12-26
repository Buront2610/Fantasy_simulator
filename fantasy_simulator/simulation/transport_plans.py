"""Read-only carrier availability and consequences of a single proposed repair."""

from dataclasses import asdict, dataclass
from typing import Any

from ..adventure.choices import segment_mode
from ..adventure.constants import CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY
from ..adventure.itinerary import TravelLeg
from ..adventure.roadwork import available_repairs
from ..adventure.roles import capability
from ..adventure.routing import capture_travel_network, shortest_itinerary, with_reopened_road
from ..adventure.schedule import mission_intervals, work_duration
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from .adventure_travel import MAX_RETURN_WAIT_DAYS, TransportEstimate, _leg_days, estimate_transport, party_travel_days
from .roadwork import _alternative_days


@dataclass(frozen=True)
class WaitingParty:
    adventure_id: str
    character_id: str
    name: str
    site_id: str
    home_id: str
    days_left: int
    in_time: bool
    return_days: int

    def home_day(self, opening_day: int) -> int | None:
        # A waiting party checks the road again the day after the carrier finishes.
        if opening_day > self.days_left:
            return None
        return opening_day + 1 + self.return_days


@dataclass(frozen=True)
class RepairForecast:
    order: RepairOrder
    transport: TransportEstimate
    direct: int
    detour: int | None
    waiting: tuple[WaitingParty, ...]

    def opening_day(self, choice: str | None = None) -> int:
        """Today is day one. An approach decision, when prompted, takes the next tick."""
        if choice is None:
            return self.transport.objective_day
        if choice not in (CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY):
            raise ValueError("A retreat has no opening day")
        return 2 + self.transport.approach_days + work_duration(self.transport.handling, segment_mode(choice))

    def to_dict(self) -> dict[str, Any]:
        days = {"uninterrupted": self.opening_day(), CHOICE_PRESS_ON: self.opening_day(CHOICE_PRESS_ON),
                CHOICE_PROCEED_CAUTIOUSLY: self.opening_day(CHOICE_PROCEED_CAUTIOUSLY)}
        return {
            "opening_days": days,
            "waiting": [
                {**asdict(party), "home_days": {key: party.home_day(day) for key, day in days.items()}}
                for party in self.waiting
            ],
            "order": self.order.to_dict(), "quantity": ROAD_SILVER, "transport": self.transport.to_dict(),
            "direct": self.direct, "detour": self.detour,
        }


def _waiting_parties(
    world: Any, before: dict[str, tuple[TravelLeg, ...]], after: dict[str, tuple[TravelLeg, ...]],
    tick: int, opening_day: int,
) -> tuple[WaitingParty, ...]:
    result = []
    for run in world.active_adventures:
        trip = run.itinerary
        if run.state != "returning" or trip is None or not trip.waiting_for_route or trip.waiting_since_tick is None:
            continue
        location = trip.current_site_id
        if shortest_itinerary(before, location, run.origin) is not None:
            continue
        path = shortest_itinerary(after, location, run.origin)
        if not path or run.schedule is None:
            continue
        members = [world.get_character_by_id(mid) for mid in run.member_ids]
        journey = party_travel_days(run, members, run.schedule.route_days, path)
        # Existing parties are processed before a newly dispatched carrier on the cutoff day.
        remaining = max(0, trip.waiting_since_tick + MAX_RETURN_WAIT_DAYS - tick)
        result.append(WaitingParty(run.adventure_id, run.character_id, run.character_name, location, run.origin,
                                   remaining, opening_day <= remaining, journey))
    return tuple(sorted(result, key=lambda party: (party.days_left, party.adventure_id)))


def forecast_repair(world: Any, carrier: Any, order: RepairOrder, interval: int, tick: int) -> RepairForecast:
    """Compare open paths now and after success, without sampling hazards or promising survival."""
    if order not in available_repairs(world, [order.destination]):
        raise ValueError("Unavailable road repair")
    route = next(edge for edge in world.get_routes_for_site(order.destination) if edge.route_id == order.route_id)
    leg = TravelLeg(order.destination, order.other_end, route.distance * route.base_cost, route.route_id)
    before = capture_travel_network(world)
    after = with_reopened_road(before, leg)
    estimate = estimate_transport(world, carrier, order.destination, interval, after_repair=after)
    days, _ = mission_intervals("transport", interval, world._setting_bundle.world_definition.route_days_per_cost)
    scout = capability([carrier], "scout").score
    direct = _leg_days(leg, days, 1.0, scout)
    detour = _alternative_days(before, leg, days, 1.0, scout)
    waiting = _waiting_parties(world, before, after, tick, estimate.objective_day)
    return RepairForecast(order, estimate, direct, detour, waiting)
