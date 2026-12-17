"""The northern four-site circuit, priced and routed by the game's travel primitives."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil

from ..adventure.cargo_model import CargoLoad
from ..adventure.itinerary import AdventureItinerary, TravelLeg
from ..adventure.routing import shortest_itinerary
from ..assets.ledger import AssetLedger
from ..assets.models import AssetRef
from ..content.setting_bundle import WorldDefinition
from ..terrain import RouteEdge
from .model import ABBEY, BRIDGE, BROOK, INLAY, PASS, REQUIRED, SILVER, TOLL, GreyPass, Trip


def circuit(definition: WorldDefinition) -> dict[str, RouteEdge]:
    places = {PASS, TOLL, BROOK, ABBEY}
    routes = {r.route_id: RouteEdge.from_dict(r.to_dict()) for r in definition.route_seeds
              if {r.from_site_id, r.to_site_id} <= places}
    if set(routes) != {BRIDGE, "route_004", "route_012", "route_006"}:
        raise ValueError("Unexpected Grey Pass circuit")
    routes[BRIDGE].blocked = True
    return routes


def path(state: GreyPass, origin: str, destination: str, *, before_slide: bool = False) -> list[TravelLeg]:
    roads: dict[str, list[TravelLeg]] = {}
    for edge in state.routes.values():
        if edge.blocked and not before_slide:
            continue
        a, b = edge.from_site_id, edge.to_site_id
        for source, target in ((a, b), (b, a)):
            leg = TravelLeg(source, target, edge.distance * edge.base_cost, edge.route_id)
            roads.setdefault(source, []).append(leg)
    legs = shortest_itinerary({site: tuple(arcs) for site, arcs in roads.items()}, origin, destination)
    if not legs:
        raise ValueError("Missing travel route")
    return legs


def days(legs: list[TravelLeg]) -> int:
    # Local scale only: road = 4 days; mountain pass = 8. No monthly-cadence multiplier.
    return sum(ceil(4 * leg.cost) for leg in legs)


def detour_legs(state: GreyPass) -> list[TravelLeg]:
    return [leg for a, b in ((PASS, TOLL), (TOLL, BROOK), (BROOK, ABBEY)) for leg in path(state, a, b)]


def detour_days(state: GreyPass) -> int:
    return days(detour_legs(state))


def character(key: str) -> AssetRef:
    return AssetRef("character", key)


def site(key: str) -> AssetRef:
    return AssetRef("site", key)


def initial_stock(ledger: AssetLedger) -> None:
    for origin, owner in ((TOLL, "owner"), (PASS, "merchant")):
        ledger.transfer_stock(SILVER, site(origin), site(origin), character(owner), site(origin), 3,
                              operation_id=f"issue:{owner}", tick=0)


@dataclass(frozen=True)
class Plan:
    legs: list[TravelLeg]
    members: tuple[str, ...]
    setup: int
    work: int
    quantity: int

    @property
    def duration(self) -> int:
        return self.setup + days(self.legs) + self.work

    @property
    def short(self) -> bool:
        return any(leg.route_id == BRIDGE for leg in self.legs)


def scout_available(state: GreyPass) -> bool:
    scout = state.people["scout"]
    return scout.alive and scout.location_id == PASS and not scout.active_adventure_id and "survey" not in state.tasks


def itinerary(state: GreyPass, job: str) -> Plan:
    if job == "supply":
        return Plan(path(state, TOLL, PASS), ("carrier",), 0, 1, REQUIRED)
    legs = path(state, PASS, ABBEY)
    if job == "freight":
        return Plan(legs, ("merchant",), 0, 1, 2)
    if job != "rescue":
        raise ValueError("Unknown trip")
    if scout_available(state):
        return Plan(legs, ("medic", "scout"), 0, 0, 0)
    return Plan(legs, ("medic",), 4, 0, 0)


def depart(state: GreyPass, job: str, plan: Plan) -> None:
    origin = plan.legs[0].origin
    cargo = None
    if plan.quantity:
        owner = character("owner" if job == "supply" else "merchant")
        cargo = CargoLoad(SILVER, plan.quantity, "site", "in_transit")
        cargo.validate()
        load = plan.quantity + int(job == "freight" and not plan.short)
        state.assets.transfer_stock(SILVER, owner, site(origin), owner, character(plan.members[0]), load,
                                    operation_id=f"load:{job}", tick=state.day)
    for member in plan.members:
        state.people[member].active_adventure_id = job
    trip = Trip(plan.members, AdventureItinerary(origin, list(plan.legs)), cargo,
                tuple(leg.route_id or "" for leg in plan.legs),
                state.day + plan.duration - plan.work, plan.work, plan.setup)
    state.trips[job] = trip
    _start_leg(state, trip)


def _start_leg(state: GreyPass, trip: Trip) -> None:
    track = trip.itinerary
    if trip.delay or not track.remaining_legs:
        return
    track.active_leg = track.remaining_legs.pop(0)
    track.departure_tick = state.day
    track.arrival_tick = state.day + days([track.active_leg])
    track.validate()


def advance_trip(state: GreyPass, job: str, trip: Trip) -> None:
    track = trip.itinerary
    if trip.delay:
        trip.delay -= 1
        _start_leg(state, trip)
        return
    if track.active_leg and track.arrival_tick == state.day:
        track.current_site_id = track.active_leg.destination
        track.active_leg = track.departure_tick = track.arrival_tick = None
        for member in trip.members:
            state.people[member].location_id = track.current_site_id
        if job == "freight" and track.current_site_id == TOLL:
            merchant = character("merchant")
            state.assets.transfer_stock(SILVER, merchant, merchant, site(TOLL), site(TOLL), 1,
                                        operation_id="gate:fee", tick=state.day)
            state.note("fee", "start.freight", operations=("gate:fee",))
        elif track.current_site_id == TOLL:
            state.note("gate.rescue", "start.rescue")
        if track.current_site_id == BROOK:
            state.note(f"transit.{job}", f"start.{job}")
        if trip.cargo and not track.remaining_legs:
            state.note(f"dock.{job}", f"start.{job}")
        track.visited_destination = not track.remaining_legs
        _start_leg(state, trip)
    if state.day == trip.arrival + trip.work_days:
        if not track.visited_destination:
            raise ValueError("Work begun before arrival")
        for member in trip.members:
            state.people[member].active_adventure_id = None
        if trip.cargo:
            _unload(state, trip, job)
        else:
            _treat(state)


def _unload(state: GreyPass, trip: Trip, job: str) -> None:
    destination = trip.itinerary.current_site_id
    cargo = trip.cargo
    if not cargo or cargo.state != "in_transit":
        raise ValueError("Not carrying cargo")
    if job == "supply":
        grant = state.contract
        if (destination != grant.receiver or cargo.quantity != grant.units or grant.received
                or trip.members != (grant.carrier,)):
            raise ValueError("Wrong contract delivery")
        owner = recipient = character(grant.owner)
    else:
        if destination != ABBEY:
            raise ValueError("Wrong abbey delivery")
        owner, recipient = character("merchant"), site(ABBEY)
    state.assets.transfer_stock(SILVER, owner, character(trip.members[0]), recipient, site(destination), cargo.quantity,
                                operation_id=f"receipt:{job}", tick=state.day)
    if job == "supply":
        state.contract.received = cargo.quantity
    cargo.state = "delivered"
    state.note(job, f"dock.{job}", operations=(f"receipt:{job}",))


def _treat(state: GreyPass) -> None:
    target = state.people["patient"]
    if not target.alive or target.location_id != ABBEY or not target.is_dying:
        state.note("late", "start.rescue", "loss")
        return
    target.injury_status = "none"
    target.update_mutual_relationship(state.people["medic"], 25, 12)
    target.add_relation_tag("medic", "rescuer", "rescue")
    state.note("rescue", "start.rescue")


def authorized_stock(state: GreyPass) -> bool:
    """One contract for this bridge, this site and this owner. Custody is not consent."""
    receipt = state.assets.operations.get("receipt:supply", {})
    grant = state.contract
    return (state.routes[BRIDGE].blocked and "consent" in state.events and "supply" in state.events
            and (grant.owner, grant.receiver, grant.purpose) == ("owner", PASS, BRIDGE)
            and grant.permitted == grant.received == grant.units == REQUIRED and grant.installed == 0
            and receipt.get("new_holder") == site(PASS).to_dict()
            and receipt.get("new_owner") == character("owner").to_dict()
            and receipt.get("quantity") == REQUIRED
            and state.assets.stocks.get((SILVER, character("owner"), site(PASS)), 0) >= REQUIRED
            and "keystone" not in state.assets.operations)


def repair(state: GreyPass) -> None:
    if "repair" in state.events:
        return
    if not authorized_stock(state) or "survey" not in state.events:
        state.note("suspended", "start.repair")
        return
    # Conserve physical material in the v9 ledger. Installed silver is no longer spendable.
    state.assets.transfer_stock(SILVER, character("owner"), site(PASS), site(PASS), site(INLAY), REQUIRED,
                                operation_id="keystone", tick=state.day)
    state.contract.installed = REQUIRED
    state.routes[BRIDGE].blocked = False
    state.note("repair", "start.repair", "consent", "supply", "survey", operations=("keystone",))
