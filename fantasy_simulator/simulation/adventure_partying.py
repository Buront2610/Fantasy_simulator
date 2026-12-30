"""Adventure start and party-formation helpers for the simulator."""

from __future__ import annotations

from typing import TYPE_CHECKING, List
from math import ceil

from ..character_model.life_stages import can_depart, require_departure
from ..adventure.archive import visit_source
from ..adventure.scribes import copy_request
from ..adventure.excavation import dig_source
from ..adventure.schedule import AdventureSchedule, mission_intervals
from ..adventure.cargo import load_cargo
from ..adventure.roadwork import assigned_repair, is_local_repair
from ..adventure.roles import choose_companions

from ..adventure import (
    SUPPLY_FULL,
    AdventureRun,
    create_adventure_run,
    default_retreat_rule_for_policy,
    generate_adventure_id,
)
from ..i18n import tr
from .adventure_travel import TransportEstimate, estimate_transport, initialize_itinerary
from .adventure_objectives import prepare_objective, rescue_dispatch_params, try_start_rescue
from .adventure_transaction import AdventureTransaction, restore_start_rng_on_failure
from .calendar import annual_probability_to_fraction
from .population import population_pressure_factor

if TYPE_CHECKING:
    from random import Random
    from typing import Any

    from ..character import Character
    from ..assets.medicine import MedicineOrder
    from ..assets.roadwork import RepairOrder
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from .transport_plans import RepairForecast


# Maximum party size for auto-formed parties
_MAX_PARTY_SIZE = 3
# Probability that a new adventure attempt forms a party (vs solo)
_PARTY_FORMATION_CHANCE = 0.30


def _medicine_params(world: World, order: MedicineOrder, destination: str) -> dict[str, Any]:
    donor = world.get_character_by_id(order.donor_id)
    patient = world.get_character_by_id(order.patient_id)
    if donor is None or patient is None:
        raise ValueError("Missing donor or patient")
    return dict(medicine=order.to_dict(), cause_event_id=order.request_id, donor=donor.name, patient=patient.name,
                deadline=order.deadline, destination_id=destination)


def _repair_departure(world: World, run: AdventureRun, repair: RepairOrder,
                      params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    cargo = run.objective.cargo if run.objective else None
    if cargo is None:
        raise ValueError("Missing repair cargo")
    params.update(repair=repair.to_dict(), other=world.location_name(repair.other_end))
    if repair.closure_event_id:
        params["cause_event_id"] = repair.closure_event_id
    if cargo.survey_id:
        params.update(survey_id=cargo.survey_id, cause_event_ids=[cargo.survey_id])
        if cargo.cautious_work:
            params["cautious_work"] = True
    if is_local_repair(run):
        return "events.local_repair_departure.summary", params
    return "events.repair_departure.summary", params


def _departure_event(world: World, run: AdventureRun, party: str) -> tuple[str, dict[str, Any]]:
    """Snapshot names at departure alongside the stable mission references."""
    goal = run.objective
    if goal is None:
        raise ValueError("Departures require an objective")
    if goal.purpose == "rescue":
        return "events.rescue_departure.summary", rescue_dispatch_params(world, run)
    params: dict[str, Any] = {"name": run.character_name, "destination": world.location_name(run.destination)}
    if goal.study_volume:
        params.update(copy_request=copy_request(run), cause_event_id=goal.evidence_event_id)
        return "events.manuscript_departure.summary", params
    archive = visit_source(world, run)
    if archive is not None:
        params.update(archive=archive, adventure_id=run.adventure_id, cause_event_id=goal.evidence_event_id)
        if goal.study_estate:
            keeper = world.get_character_by_id(archive["keeper_id"])
            if not keeper or keeper.alive:
                raise ValueError("Estate requires a deceased custodian")
            params["keeper"] = keeper.name
            return "events.estate_departure.summary", params
        params["reader"] = archive["reader"]
        return "events.study_departure.summary", params
    cargo = goal.cargo
    if cargo is not None:
        params["quantity"] = cargo.quantity
        if cargo.medicine is not None:
            params.update(_medicine_params(world, cargo.medicine, run.destination), resource_key=cargo.resource)
            return "events.medicine_departure.summary", params
        repair = assigned_repair(run)
        if repair is None:
            params.update(resource_key=cargo.resource, resource=tr(f"assets.kind_{cargo.resource}"))
            return "events.cargo_departure.summary", params
        return _repair_departure(world, run, repair, params)
    if source := dig_source(world, run):
        params.update(excavation_id=goal.excavation_id, dig_site_id=run.destination, layer=source.event.year)
        return "events.excavation_departure.summary", params
    if goal.sought_asset:
        params.update(resource_key=goal.sought_asset, resource=tr(f"assets.kind_{goal.sought_asset}"),
                      search_site_id=run.destination)
        return "events.search_departure.summary", params
    params["origin"] = world.location_name(run.origin)
    if run.is_party:
        params["party"] = party
        return "events.party_set_out.summary", params
    return "events.adventure_set_out.summary", params


def _require_departure_party(world: World, run: AdventureRun, members: list[Character]) -> None:
    if any(world.get_character_by_id(member.char_id) is not member for member in members):
        raise ValueError("Adventure must start with live world character instances")
    ids = [member.char_id for member in members]
    if not ids or ids != run.member_ids or len(set(ids)) != len(ids) or ids[0] != run.character_id:
        raise ValueError("Adventure departure roster must match the leader and party")
    purpose = run.objective.purpose if run.objective else "explore"
    for member in members:
        if (not member.alive or member.injury_status != "none" or member.active_adventure_id is not None
                or member.location_id != run.origin):
            raise ValueError("Adventure departure requires available participants at the origin")
        require_departure(member, world, leader=member.char_id == run.character_id, purpose=purpose)


class AdventureStartMixin:
    """Mixin for creating solo and party adventures."""

    if TYPE_CHECKING:
        world: World
        state_revision: int
        adventure_steps_per_year: int
        elapsed_days: int
        rng: Random
        id_rng: Random

        def _record_world_event(
            self, description: str, *, kind: str, location_id: str | None = None,
            primary_actor_id: str | None = None, secondary_actor_ids: list[str] | None = None,
            cause_event_ids: list[str] | None = None, severity: int = 1,
            summary_key: str = "", render_params: dict[str, Any] | None = None,
        ) -> WorldEventRecord: ...

    def _adventure_interval(self) -> int:
        return max(1, ceil(self.world.days_per_year / max(1, self.adventure_steps_per_year)))

    def _transport_interval(self) -> int:
        if self.adventure_steps_per_year <= 0:
            raise ValueError("Adventure progression is disabled")
        return self._adventure_interval()

    def estimate_cargo_transport(self, carrier_id: str, destination: str) -> TransportEstimate:
        carrier = self.world.get_character_by_id(carrier_id)
        if carrier is None:
            raise ValueError("Unknown carrier")
        return estimate_transport(self.world, carrier, destination, self._transport_interval())

    def preview_road_repair(self, carrier: Character, repair: RepairOrder) -> RepairForecast:
        from .transport_plans import forecast_repair
        return forecast_repair(self.world, carrier, repair, self._transport_interval(), self.elapsed_days + 1)

    def start_cargo_transport(self, carrier_id: str, destination: str, resource: str, quantity: int,
                              *, source_kind: str = "character", repair: RepairOrder | None = None,
                              survey_id: str | None = None, cautious_work: bool = False,
                              medicine: MedicineOrder | None = None) -> AdventureRun:
        from .cargo_dispatch import start_transport
        return start_transport(self, carrier_id, destination, resource, quantity, source_kind=source_kind,
                               repair=repair, survey_id=survey_id, cautious_work=cautious_work, medicine=medicine)

    @restore_start_rng_on_failure
    def _maybe_start_adventure(self, year_fraction: float = 1.0) -> None:
        """Start at most one new adventure during the current simulation step."""
        candidates = [
            c for c in self.world.characters
            if c.alive and c.active_adventure_id is None
            and c.injury_status not in ("injured", "serious", "dying") and can_depart(c, self.world)
        ]
        if not candidates:
            return
        if try_start_rescue(self, candidates):
            return
        annual_start_chance = min(0.65, 0.25 * population_pressure_factor(self.world))
        start_chance = (
            annual_start_chance
            if year_fraction >= 1.0
            else annual_probability_to_fraction(annual_start_chance, year_fraction)
        )
        if self.rng.random() >= start_chance:
            return

        if len(candidates) >= 2 and self.rng.random() < _PARTY_FORMATION_CHANCE:
            self._start_party_adventure(candidates)
        else:
            self._start_solo_adventure(candidates)

    @restore_start_rng_on_failure
    def _start_solo_adventure(self, candidates: List["Character"]) -> None:
        """Pick one candidate and start a solo adventure."""
        leaders = [c for c in candidates if can_depart(c, self.world, leader=True)]
        if not leaders:
            return
        char = self.rng.choice(leaders)
        try:
            run = create_adventure_run(char, self.world, rng=self.rng, id_rng=self.id_rng)
        except ValueError:
            return
        self._commit_adventure_start(run, [char])

    @restore_start_rng_on_failure
    def _start_party_adventure(self, candidates: List["Character"]) -> None:
        """Form a small party from candidates and start a shared adventure."""
        candidates = [c for c in candidates if can_depart(c, self.world)]
        leaders = [c for c in candidates if can_depart(c, self.world, leader=True)]
        if not leaders:
            return
        leader = self.rng.choice(leaders)
        size = self.rng.choice(range(2, _MAX_PARTY_SIZE + 1))
        size = min(size, len(candidates))
        needed_companions = max(0, size - 1)
        selected_companions = choose_companions(leader, candidates, needed_companions)
        members = [leader] + selected_companions
        leader = members[0]

        try:
            run = create_adventure_run(leader, self.world, rng=self.rng, id_rng=self.id_rng)
        except ValueError:
            return

        run.party_id = generate_adventure_id(self.id_rng)
        selected_policy = self._select_party_policy(members)
        run.set_party_configuration(
            member_ids=[m.char_id for m in members],
            policy=selected_policy,
            retreat_rule=default_retreat_rule_for_policy(selected_policy),
        )
        run.supply_state = SUPPLY_FULL

        if len(members) > 1:
            party_names = self._format_party_names(members)
            origin_name = self.world.location_name(run.origin)
            dest_name = self.world.location_name(run.destination)
            run.detail_log = [
                tr("detail_party_set_out", party=party_names, origin=origin_name, destination=dest_name)
            ]

        self._commit_adventure_start(run, members)

    def _commit_adventure_start(self, run: AdventureRun, members: List["Character"], *,
                                requested: bool = False) -> None:
        _require_departure_party(self.world, run, members)
        with AdventureTransaction(self, run):
            objective = prepare_objective(self.world, run)
            route_days, work_days = mission_intervals(
                objective.purpose, self._adventure_interval(),
                self.world._setting_bundle.world_definition.route_days_per_cost,
            )
            run.schedule = AdventureSchedule.begin(self.elapsed_days + 1, work_days, len(members),
                                                   route_days=route_days)
            run.schedule.segment_mode = objective.work_pace
            initialize_itinerary(self.world, run, self.elapsed_days + 1)
            asset_operations = load_cargo(self.world, run, self.elapsed_days + 1)
            for member in members:
                member.active_adventure_id = run.adventure_id
                if member.residence_location_id is None:
                    member.residence_location_id = member.location_id
                member.add_history(tr(
                    "repair.local_history" if is_local_repair(run) else "set_out_for_adventure", year=self.world.year,
                    origin=self.world.location_name(run.origin), destination=self.world.location_name(run.destination),
                ))
            self.world.add_adventure(run)
            key, params = _departure_event(self.world, run, self._format_party_names(members))
            params["adventure_id"] = run.adventure_id
            if requested or objective.purpose in ("transport", "study"):
                params["player_action"] = True
            if asset_operations:
                params["asset_operations"] = asset_operations
            text = tr(key, **params)
            run.summary_log[:] = [text]
            if (objective.purpose == "rescue" or objective.sought_asset or objective.excavation_id
                    or objective.study_volume or is_local_repair(run)):
                run.detail_log.append(text)
            record = self._record_world_event(
                text, kind="adventure_started", location_id=run.origin,
                primary_actor_id=run.character_id, secondary_actor_ids=run.member_ids[1:], severity=2,
                summary_key=key, render_params=params,
            )
            self.world.assets.bind_event(asset_operations, record.record_id)
            run.related_event_ids.append(record.record_id)
        self.state_revision += 1

    def _select_party_policy(self, members: List["Character"]) -> str:
        """Select a party policy through the coordinator compatibility symbol."""
        from . import adventure_coordinator

        return adventure_coordinator.select_party_policy(members, self.rng)

    @staticmethod
    def _format_party_names(members: List["Character"], max_shown: int = 3) -> str:
        """Return a display string for party members  (e.g. 'Aldric & Lysara')."""
        return AdventureStartMixin._format_party_names_from_list([m.name for m in members], max_shown=max_shown)

    @staticmethod
    def _format_party_names_from_list(names: List[str], max_shown: int = 3) -> str:
        shown = names[:max_shown]
        result = " & ".join(shown)
        if len(names) > max_shown:
            result += f" +{len(names) - max_shown}"
        return result
