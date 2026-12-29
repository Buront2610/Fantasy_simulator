"""Dispatch a single dose, follow the actual shipment and revisit the two accounts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..adventure.roadwork import assigned_repair
from ..app.medicine import (
    MedicinePlan, medicine_hazard, medicine_plans, medicine_status, prospective_patients,
    request_medicine, start_medicine_plan,
)
from ..app.medicine_opening import DUE_DAYS
from ..assets.roadwork import ROAD_SILVER
from ..chronicles.archive import Archive, BURIAL_YEARS, Key
from ..i18n import tr
from ..language.loan_history import loan_at
from .chronicle_presenter import language
from ..world_event.rendering import render_event_record
from .chronicle_actions import choose
from .chronicle_eras import follow_into_future
from .screen_adventures import prompt_adventure_option
from .screen_cargo import request_cargo_transport, risk_percent
from .screen_chronicles import _browse

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..world_event.models import WorldEventRecord
    from .screen_simulation import Simulator
    from .ui_context import UIContext


def _name(sim: Simulator, actor_id: str) -> str:
    actor = sim.world.get_character_by_id(actor_id)
    if not actor:
        raise ValueError("Missing person in medicine shipment")
    return actor.name


def _label(sim: Simulator, plan: MedicinePlan) -> str:
    donor = _name(sim, plan.order.donor_id)
    if plan.repair:
        action = tr("medicine.repair", builder=_name(sim, plan.builder_id), silver=ROAD_SILVER, donor=donor)
    elif plan.carrier_id != plan.order.donor_id:
        action = tr("medicine.entrust", donor=donor, carrier=_name(sim, plan.carrier_id))
    else:
        action = tr("medicine.swift" if plan.order.swift else "medicine.owner", donor=donor)
    route = " → ".join(sim.world.location_name(site) for site in plan.travel.route)
    left = plan.order.deadline - plan.arrival
    margin = tr("medicine.slack" if left >= 0 else "medicine.delay", days=abs(left))
    return tr("medicine.option", action=action, route=route, day=plan.arrival, margin=margin,
              risk=risk_percent(medicine_hazard(sim, plan)))


def _run_for(sim: Simulator, request: WorldEventRecord) -> AdventureRun | None:
    repair = None
    for run in sim.world.active_adventures:
        cargo = run.objective.cargo if run.objective else None
        if cargo and cargo.medicine and cargo.medicine.request_id == request.record_id:
            return run
        order = assigned_repair(run)
        if order and order.other_end == request.location_id:
            repair = run
    return repair if medicine_status(sim, request) == "open" else None


def _follow(sim: Simulator, ctx: UIContext, run: AdventureRun) -> bool:
    """Stop for decisions. Requote immediately on reopening, before the worker packs up."""
    if sim.adventure_steps_per_year <= 0:
        ctx.out.print_dim(tr("cargo.paused"))
        return False
    start = sim.elapsed_days
    while not run.is_resolved and sim.elapsed_days - start < 365:
        pending = sim.get_pending_adventure_choices()
        if pending and not prompt_adventure_option(sim, pending[0], ctx):
            return False
        if not sim.advance_until_decision(1):
            return False
        if run.objective and run.objective.cargo and run.objective.cargo.repair and run.objective.status != "active":
            break
    if run.objective and run.objective.cargo and run.objective.cargo.medicine:
        return True  # Show collection, treatment and return in chronological order in the receipt.
    for event in sim.world.event_records:
        if (event.absolute_day and event.absolute_day > start
                and event.render_params.get("adventure_id") == run.adventure_id
                and event.kind not in ("adventure_travel", "adventure_started", "adventure_arrived")):
            ctx.out.print_wrapped(tr("crossroads.day", day=event.absolute_day,
                                     news=render_event_record(event, world=sim.world)))
    return True


def _history(sim: Simulator, request: WorldEventRecord) -> list[WorldEventRecord]:
    kinds = {"adventure_started", "adventure_medicine_given", "adventure_medicine_missed"}
    return [e for e in sim.world.event_records if e.kind in kinds
            and isinstance(e.render_params.get("medicine"), dict)
            and e.render_params["medicine"].get("request_id") == request.record_id]


def _word_travelled(sim: Simulator, ctx: UIContext, event_id: str) -> None:
    world = sim.world
    for cursor, change in enumerate(world.language_evolution_history, start=1):
        if change.cause_event_id != event_id or change.kind != "borrowing":
            continue
        grammar = world.language_engine.grammar_at(world.language_evolution_history)
        loan = loan_at(grammar, cursor)
        old = loan.previous.surface if loan.previous else tr("chronicle.lost")
        ctx.out.print_wrapped(tr("medicine.loan", year=change.year, donor=language(world, loan.source.language_key),
                                 recipient=language(world, change.language_key), previous=old,
                                 source=loan.source.surface, adopted=change.payload["form"]))


def _receipt(sim: Simulator, ctx: UIContext, events: list[WorldEventRecord]) -> None:
    if not events:
        return
    world = sim.world
    ids = {event.render_params["adventure_id"] for event in events}
    for event in world.event_records:
        if event.render_params.get("adventure_id") not in ids:
            continue
        if event.kind in ("adventure_travel", "adventure_arrived"):
            continue
        news = render_event_record(event, world=world)
        ctx.out.print_wrapped(tr("crossroads.day", day=event.absolute_day, news=news))
    start = next(e for e in reversed(events) if e.kind == "adventure_started")
    params = start.render_params
    key = f"cargo:{params['adventure_id']}"
    returned = world.assets.operations.get(key + ":return")
    used = world.assets.operations.get(key + ":deliver")
    if returned:
        ctx.out.print_dim(tr("medicine.returned", donor=params["donor"], day=returned["tick"],
                             site=world.location_name(returned["new_holder"]["id"])))
    elif used:
        ctx.out.print_dim(tr("medicine.consumed", day=used["tick"], patient=params["patient"]))
        _word_travelled(sim, ctx, used["event_id"])
    else:
        ctx.out.print_dim(tr("medicine.unspent", donor=params["donor"]))


def _offer(sim: Simulator, ctx: UIContext, request: WorldEventRecord) -> MedicinePlan | None:
    plans = medicine_plans(sim, request.record_id)
    if not plans:
        ctx.out.print_dim(tr("medicine.no_stock"))
        return None
    for repair in dict.fromkeys(p.repair for p in plans if p.repair):
        ctx.out.print_warning(tr("medicine.closed", origin=sim.world.location_name(repair.destination),
                                 town=sim.world.location_name(repair.other_end)))
    ctx.out.print_wrapped(tr("medicine.stock", material=tr("assets.kind_monster_trophy")))
    ctx.out.print_dim(tr("medicine.estimate"))
    return choose(ctx, tr("medicine.choose"), [(p, _label(sim, p)) for p in plans])


def _show_result(sim: Simulator, ctx: UIContext, event: WorldEventRecord) -> None:
    archive = Archive.current(sim.world)
    if sim.world.year - event.year >= BURIAL_YEARS:
        rows = [(Key(event.record_id, t.site_id), sim.world.location_name(t.site_id)) for t in event.tablets]
        key = choose(ctx, tr("chronicle.locate"), rows)
    else:
        key = Key(event.record_id, event.tablets[0].site_id)
        _, key = follow_into_future(sim, ctx, archive, key, announce=False)
    _browse(sim, ctx, key)


def _dispatch(sim: Simulator, ctx: UIContext, request: WorldEventRecord) -> AdventureRun | None:
    plan = _offer(sim, ctx, request)
    if not plan:
        return None
    choices = [("watch", tr("medicine.follow")), ("send", tr("medicine.send"))]
    action = choose(ctx, tr("medicine.order"), choices)
    if action is None:
        return None
    run = start_medicine_plan(sim, plan)
    if action == "send" or plan.repair:
        ctx.out.print_wrapped(run.summary_log[0])
    return run if action == "watch" else None


def play_medicine(sim: Simulator, ctx: UIContext, request: WorldEventRecord) -> None:
    world, out = sim.world, ctx.out
    while True:
        events = _history(sim, request)
        result = next((e for e in reversed(events) if e.tablets), None)
        if world.year - request.year >= BURIAL_YEARS:
            if result:
                _show_result(sim, ctx, result)
            else:
                out.print_dim(tr("medicine.lost"))
            return
        status = medicine_status(sim, request)
        out.print_heading(tr("medicine.title", today=sim.elapsed_days + 1, state=tr("medicine.status." + status)))
        if not events or status == "open":
            out.print_wrapped(render_event_record(request, world=world))
        _receipt(sim, ctx, events)
        current = _run_for(sim, request)
        if current:
            if not choose(ctx, tr("medicine.resume", name=current.character_name), [(True, tr("medicine.follow"))]):
                return
        elif status != "open":
            if result:
                _show_result(sim, ctx, result)
            return
        else:
            current = _dispatch(sim, ctx, request)
            if not current:
                return
        if not _follow(sim, ctx, current) or _run_for(sim, request) is current:
            return


def has_medicine(sim: Simulator) -> bool:
    return bool(sim.world.get_events_by_kind("medicine_requested") or prospective_patients(sim))


def transport_menu(sim: Simulator, ctx: UIContext) -> bool:
    if not has_medicine(sim):
        return request_cargo_transport(sim, ctx)
    world = sim.world
    entries = [("cargo", tr("cargo.menu"))]
    requests = world.get_events_by_kind("medicine_requested")
    for request in reversed(requests):
        label = (tr("medicine.old", year=request.year, site=world.location_name(request.location_id or ""))
                 if world.year - request.year >= BURIAL_YEARS else render_event_record(request, world=world))
        entries.append(("request/" + request.record_id, label))
    entries.extend(("new/" + p.char_id, tr("medicine.new", patient=p.name, site=world.location_name(p.location_id),
                                           days=DUE_DAYS)) for p in prospective_patients(sim))
    selection = choose(ctx, tr("medicine.menu"), entries)
    if not selection:
        return False
    if selection == "cargo":
        return request_cargo_transport(sim, ctx)
    before = sim.state_revision, sim.elapsed_days
    action, _, key = selection.partition("/")
    request = request_medicine(sim, key, DUE_DAYS) if action == "new" else world.get_event_by_id(key)
    if request:
        play_medicine(sim, ctx, request)
    return before != (sim.state_revision, sim.elapsed_days)
