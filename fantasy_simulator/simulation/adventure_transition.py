"""Resolve on isolated party state, then commit state, facts and completion together."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from typing import Any

from ..adventure.archive import visit_source
from ..adventure.excavation import dig_source
from ..adventure.search import prior_discovery
from ..adventure.itinerary import affected_location_ids
from ..adventure.roles import role_holders
from ..adventure.cargo import settle_cargo
from ..adventure.medicine import assigned_medicine
from ..assets.medicine import healed_requests
from ..adventure.cargo_validation import validate_cargo_shipment

from ..adventure.results import AdventureStepResult, step_fact_result
from ..adventure.validation import validate_adventure_run_payload
from ..i18n import tr
from ..world_language.estates import estate_page
from ..world_language.medicine import bedside_speech
from ..adventure.routing import capture_travel_network, validate_itinerary_references
from ..adventure.rescue import finalize_objective, reassess_rescue
from ..adventure.road_search import road_search
from ..adventure.roadwork import abandon_stale_order, still_closed
from .adventure_objectives import rescue_source_run
from .choice_receipts import ChoiceReceipt, ChoiceRequest
from .adventure_travel import arrive_if_due, plan_departure, travel_step
from .adventure_schedule import prepare_scheduled_step
from .roadwork import commit_repair, record_crossing, repaired_crossing
from .adventure_transaction import AdventureTransaction, affected_characters, clone_rng, copy_rng_state


@dataclass(frozen=True, slots=True)
class AdventureLocationView:
    id: str
    canonical_name: str
    region_type: str
    danger: int


class AdventureDraftWorld:
    """The closed world surface used by an adventure's domain decision.

    Adding a domain write requires expanding this boundary and its rollback tests;
    there is deliberately no fallback that can mutate the live World.
    """

    tick: int

    def __init__(self, world: Any, run: Any) -> None:
        self.year = world.year
        self.assets = deepcopy(world.assets)
        self.run = deepcopy(run)
        source = rescue_source_run(world, run)
        self.original_source = source
        self.source_run = deepcopy(source) if source else None
        self.source_changed = False
        source_id = run.objective.source_adventure_id if run.objective is not None else None
        previous_run = world.get_adventure_by_id(source_id) if source_id else None
        self.rescue_origin = previous_run.origin if previous_run is not None else None
        self.travel_network = capture_travel_network(world) if run.itinerary is not None else None
        self.road_search = road_search(world, run)
        self.archive_source = visit_source(world, run)
        self.dig_source = dig_source(world, run) if run.state == "exploring" else None
        self.estate_page = (estate_page(world, self.archive_source, run.character_id)
                            if self.archive_source and "estate_event_id" in self.archive_source
                            and run.state == "exploring" else None)
        self.prior_discovery = prior_discovery(world, run)
        self.repair_is_current = still_closed(world, run)
        medicine = assigned_medicine(run)
        self.patient_recovered = bool(medicine and medicine.request_id in healed_requests(world.event_records))
        self.medicine_speech = bedside_speech(
            world, run.origin, run.destination, run.character_id, medicine.patient_id,
        ) if medicine and run.state == "exploring" else {}
        self.crossing = repaired_crossing(world, run, self.travel_network)
        self.original_characters = {member.char_id: member for member in affected_characters(world, run)}
        self.characters = {key: deepcopy(member) for key, member in self.original_characters.items()}
        self.presence = {key: world.character_presence_location_id(actor)
                         for key, actor in self.original_characters.items()}
        self.locations = {}
        for location_id in affected_location_ids(run, world):
            location = world.get_location_by_id(location_id)
            if location is None:
                raise ValueError(f"Unknown adventure location: {location_id!r}")
            self.locations[location_id] = AdventureLocationView(
                location.id, location.canonical_name, location.region_type, location.danger,
            )

    def get_character_by_id(self, character_id: str) -> Any:
        return self.characters.get(character_id)

    def get_location_by_id(self, location_id: str) -> Any:
        return self.locations.get(location_id)

    def location_name(self, location_id: str) -> str:
        return self.locations[location_id].canonical_name

    def get_adventure_by_id(self, adventure_id: str) -> Any:
        if self.source_run is not None and adventure_id == self.source_run.adventure_id:
            return self.source_run
        if adventure_id != self.run.adventure_id:
            raise ValueError("Adventure transition cannot change an unaffected adventure")
        return self.run

    def complete_adventure(self, adventure_id: str) -> None:
        self.get_adventure_by_id(adventure_id)
        # Storage moves only after the planned facts are recorded successfully.


def _dead_leader_result(draft: AdventureDraftWorld, character: Any) -> AdventureStepResult:
    run = draft.run
    death_location = run.itinerary.current_site_id if run.itinerary is not None else run.destination
    run.pending_choice = None
    run.state, run.outcome = "resolved", "death"
    run.death_member_id, run.resolution_year = character.char_id, draft.year
    run._clear_member_adventures(draft)
    character.add_history(tr(
        "history_adventure_detail", year=draft.year,
        detail=tr("detail_adventure_died", name=character.name, destination=draft.location_name(death_location)),
    ))
    return step_fact_result(run, "adventure_death", "summary_adventure_died",
                            {"name": character.name, "destination": draft.location_name(death_location)},
                            actor_id=character.char_id, location_id=death_location, severity=5)


def _attach_request(request: ChoiceRequest, result: AdventureStepResult) -> bool:
    decisions = [fact for fact in result.facts if fact.kind == "adventure_choice"]
    if not decisions:  # The draft may have been forced home by a deadline or a missing target.
        return False
    decision, = decisions
    params = decision.render_params
    if params.get("adventure_id") != request.adventure_id or params.get("selected_option") != request.option:
        raise ValueError("Decision does not match requested action")
    params.update(asdict(request))
    return True


def _validate_plan(run: Any, draft: AdventureDraftWorld, result: AdventureStepResult) -> None:
    validate_adventure_run_payload(draft.run)
    if draft.source_run is not None:
        validate_adventure_run_payload(draft.source_run)
    if result.adventure_id != run.adventure_id or result.new_state != draft.run.state:
        raise ValueError("Adventure result conflicts with its planned state")
    for fact in result.facts:
        if fact.location_id not in draft.locations:
            raise ValueError("Adventure fact refers to an unaffected location")
        if any(actor not in draft.characters for actor in (fact.primary_actor_id, *fact.secondary_actor_ids)):
            raise ValueError("Adventure fact refers to an unknown participant")


def _validate_action(
    simulator: Any, run: Any, choice: bool, option: str | None, request: ChoiceRequest | None,
) -> None:
    if simulator.world.get_adventure_by_id(run.adventure_id) is not run or run.is_resolved:
        raise ValueError("Adventure must be a live unresolved run")
    if request and (not choice or option != request.option or request.adventure_id != run.adventure_id
                    or request.choice_id != run.pending_choice_id
                    or simulator.state_revision != request.expected_revision
                    or request.command_id in simulator.choice_command_receipts):
        raise ValueError("Invalid or already applied choice request")
    validate_adventure_run_payload(run)
    validate_itinerary_references(simulator.world, run)


def apply_adventure_transition(
    simulator: Any, run: Any, *, choice: bool = False, option: str | None = None, request: ChoiceRequest | None = None,
) -> ChoiceReceipt | None:
    """Prevalidate references, plan without live writes, and atomically commit one step."""
    _validate_action(simulator, run, choice, option, request)
    draft = AdventureDraftWorld(simulator.world, run)
    character = draft.characters[run.character_id]
    rng = clone_rng(simulator.rng)
    result = _plan_step(draft, character, rng, simulator.elapsed_days + 1, choice=choice, option=option)
    if request is not None and not _attach_request(request, result):
        return None
    receipt = None
    draft.run.revision = run.revision + 1
    _validate_plan(run, draft, result)
    with AdventureTransaction(simulator, run, replacing_party=True) as transaction:
        if draft.source_run is not None:
            if draft.source_changed:
                draft.source_run.revision += 1
            draft.original_source.__dict__.clear()
            draft.original_source.__dict__.update(vars(draft.source_run))
            if draft.source_run.is_resolved:
                simulator.world.complete_adventure(draft.source_run.adventure_id)
        run.__dict__.clear()
        run.__dict__.update(vars(draft.run))
        for actor_id, original in draft.original_characters.items():
            original.__dict__.clear()
            original.__dict__.update(vars(draft.characters[actor_id]))
        if run.itinerary is not None:
            simulator.world.mark_location_visited(run.itinerary.current_site_id)
        transaction.commit_assets(draft.assets)
        copy_rng_state(simulator.rng, rng)
        choice_record_id = simulator._record_adventure_step_result(run, result)
        if any(fact.kind == "adventure_road_repaired" for fact in result.facts):
            commit_repair(simulator, run, transaction)
            validate_adventure_run_payload(run)
            validate_itinerary_references(simulator.world, run)
        validate_cargo_shipment(simulator.world, run)
        if draft.source_changed:
            validate_cargo_shipment(simulator.world, draft.original_source)
        if run.is_resolved:
            simulator._complete_resolved_adventure(run)
        if request is not None:
            receipt = ChoiceReceipt(request, choice_record_id)
            receipt.verify(simulator.world.get_event_by_id(choice_record_id))
            simulator.choice_command_receipts[request.command_id] = receipt
    simulator.state_revision += 1
    return receipt


def _plan_step(
    draft: AdventureDraftWorld, character: Any, rng: Any, tick: int, *, choice: bool, option: str | None,
) -> AdventureStepResult:
    draft.tick = tick
    duties = role_holders([draft.get_character_by_id(mid) for mid in draft.run.member_ids])
    blocked = arrive_if_due(draft, draft.run, tick) if character.alive else False
    result = _resolve_action(draft, character, rng, blocked, choice, option)
    # A rescue can also close the casualty's own trip. Settle that manifest
    # against the same ledger, and bind any actual unload to the rescue fact.
    if draft.source_changed and draft.source_run is not None:
        result = settle_cargo(draft, draft.source_run, result)
    result = settle_cargo(draft, draft.run, result)
    if draft.crossing and character.alive and not blocked:
        result = record_crossing(draft.run, result, draft.crossing)
    finalize_objective(draft, draft.run)
    _plan_following_steps(draft, tick)
    return _record_roles(result, duties) if draft.run.objective is not None else result


def _resolve_action(draft: AdventureDraftWorld, character: Any, rng: Any, blocked: bool,
                    choice: bool, option: str | None) -> AdventureStepResult:
    if character.alive:
        forced = (prepare_scheduled_step(draft.run, draft.tick)
                  or abandon_stale_order(draft, draft.run)
                  or reassess_rescue(draft, draft.run))
        if forced is not None:
            return forced
        if not choice:
            moving = travel_step(draft, draft.run, blocked=blocked)
            if moving is not None:
                return moving
    if choice:
        if not character.alive or draft.run.pending_choice is None:
            raise ValueError("Adventure choice is no longer available")
        return draft.run.resolve_choice_result(draft, character, option=option)
    if not character.alive:
        return _dead_leader_result(draft, character)
    return draft.run.step_result(character, draft, rng=rng)


def _plan_following_steps(draft: AdventureDraftWorld, tick: int) -> None:
    source = draft.source_run
    if draft.source_changed and source is not None and not source.is_resolved and source.schedule is not None:
        source.schedule.plan_next(source.state, tick)
        plan_departure(draft.travel_network, source, tick,
                       members=[draft.get_character_by_id(mid) for mid in source.member_ids])
    if draft.run.schedule is not None:
        saved = draft.road_search["saved"] if draft.road_search else 0
        draft.run.schedule.plan_next(draft.run.state, tick, search_saved=saved)
        plan_departure(draft.travel_network, draft.run, tick,
                       members=[draft.get_character_by_id(mid) for mid in draft.run.member_ids])


def _record_roles(result: AdventureStepResult, duties: dict[str, str]) -> AdventureStepResult:
    operative = {"adventure_travel", "adventure_scouted", "adventure_discovery", "adventure_injured",
                 "adventure_encounter", "adventure_rescued"}
    facts = tuple(replace(fact, render_params={**fact.render_params, "party_roles": duties})
                  if fact.kind in operative else fact for fact in result.facts)
    return replace(result, facts=facts)
