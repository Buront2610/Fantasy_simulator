"""Read-only carrier availability and consequences of a single proposed repair."""

from dataclasses import asdict, dataclass
from typing import Any

from ..adventure.cargo_model import CARGO_CAPACITY
from ..adventure.itinerary import TravelLeg
from ..adventure.roadwork import available_repairs
from ..adventure.roles import capability
from ..adventure.routing import capture_travel_network, shortest_itinerary, with_reopened_road
from ..adventure.schedule import mission_intervals
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..character_model.life_stages import can_depart
from .adventure_travel import MAX_RETURN_WAIT_DAYS, TransportEstimate, _leg_days, estimate_transport
from .roadwork import _alternative_days


def cargo_options(world: Any) -> list[tuple[Any, str, str, int]]:
    options = []
    for (resource, owner, holder), quantity in sorted(world.assets.stocks.items()):
        if owner.kind != "character" or quantity < 1:
            continue
        carrier = world.get_character_by_id(owner.reference_id)
        if carrier is None or not carrier.alive or carrier.injury_status != "none" or carrier.active_adventure_id:
            continue
        if not can_depart(carrier, world, leader=True, purpose="transport"):
            continue
        if holder not in (owner, AssetRef("site", carrier.location_id)):
            continue
        options.append((carrier, resource, holder.kind, min(quantity, CARGO_CAPACITY)))
    return options


def cargo_destinations(world: Any, carrier: Any, resource: str, available: int) -> tuple[list[str], list[RepairOrder]]:
    sites = sorted(site for site in world.reachable_location_ids(carrier.location_id) if site != carrier.location_id)
    repairs = available_repairs(world, sites) if resource == "moon_silver" and available >= ROAD_SILVER else []
    return sites, repairs


@dataclass(frozen=True)
class WaitingParty:
    adventure_id: str
    character_id: str
    name: str
    site_id: str
    home_id: str
    days_left: int
    in_time: bool


@dataclass(frozen=True)
class RepairForecast:
    order: RepairOrder
    transport: TransportEstimate
    direct: int
    detour: int | None
    waiting: tuple[WaitingParty, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order.to_dict(), "quantity": ROAD_SILVER, "transport": self.transport.to_dict(),
            "direct": self.direct, "detour": self.detour, "waiting": [asdict(party) for party in self.waiting],
        }


def _waiting_parties(
    world: Any, before: dict[str, tuple[TravelLeg, ...]], after: dict[str, tuple[TravelLeg, ...]],
    tick: int, duration: int,
) -> tuple[WaitingParty, ...]:
    result = []
    for run in world.active_adventures:
        trip = run.itinerary
        if run.state != "returning" or trip is None or not trip.waiting_for_route or trip.waiting_since_tick is None:
            continue
        location = trip.current_site_id
        if shortest_itinerary(before, location, run.origin) is not None:
            continue
        if not shortest_itinerary(after, location, run.origin):
            continue
        # Existing parties are processed before a newly dispatched carrier on the cutoff day.
        remaining = max(0, trip.waiting_since_tick + MAX_RETURN_WAIT_DAYS - tick)
        result.append(WaitingParty(run.adventure_id, run.character_id, run.character_name, location, run.origin,
                                   remaining, duration < remaining))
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
    waiting = _waiting_parties(world, before, after, tick, estimate.outbound + estimate.handling)
    return RepairForecast(order, estimate, direct, detour, waiting)
