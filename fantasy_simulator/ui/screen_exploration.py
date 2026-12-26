"""Preview an explorer, destination and search order. Only the last input dispatches anyone."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..adventure.roles import aptitude
from ..i18n import tr, tr_term
from ..app.exploration import (
    ExplorationPlan, closure_reports, exploration_leaders, exploration_options, start_exploration,
)
from ..app.repair_outings import RepairOuting, repair_outings
from .screen_input import _get_numeric_choice

if TYPE_CHECKING:
    from .screen_simulation import Simulator
    from .ui_context import UIContext


def _select_leader(sim: Simulator, ctx: UIContext, names: dict[str, str]) -> str | None:
    leaders = exploration_leaders(sim)
    if not leaders:
        message = "search.pending" if sim.get_pending_adventure_choices() else "search.blocked"
        ctx.out.print_warning(tr(message))
        return None
    for index, actor in enumerate(leaders, 1):
        languages = ", ".join(f"{names.get(key, key)} {value}" for key, value in actor.known_languages.items())
        ctx.out.print_wrapped(tr("search.leader", index=index, name=actor.name, job=tr_term(actor.job),
                                 site=sim.world.location_name(actor.location_id), scout=aptitude(actor, "scout"),
                                 lore=aptitude(actor, "lore"), languages=languages), indent=2)
    selected = _get_numeric_choice(tr("search.pick_actor"), len(leaders), ctx=ctx, retry=True)
    return leaders[selected].char_id if selected is not None else None


def _select_destination(
    sim: Simulator, ctx: UIContext, names: dict[str, str], leader_id: str,
) -> ExplorationPlan | None:
    plans = exploration_options(sim, leader_id)
    if not plans:
        ctx.out.print_warning(tr("search.empty"))
        return None
    ctx.out.print_dim(tr("search.terms"))
    reports = closure_reports(sim, plans)
    if reports:
        ctx.out.print_wrapped(tr("search.survey_hint"), indent=2)
    for index, plan in enumerate(plans, 1):
        language = tr("search.no_language")
        if plan.language_key:
            language = tr("search.language", language=names.get(plan.language_key, plan.language_key),
                          skill=plan.proficiency)
        targets = " / ".join(tr(f"assets.kind_{item}") for item in plan.targets)
        ctx.out.print_wrapped(tr("search.site", index=index, site=sim.world.location_name(plan.destination),
                                 day=1 + plan.travel.outbound, back=plan.travel.returning,
                                 language=language, targets=targets), indent=2)
        for report in reports.get(plan.destination, []):
            ctx.out.print_wrapped(tr("search.closure", year=report["year"], month=report["month"], day=report["day"],
                                     site=sim.world.location_name(report["destination"])), indent=4)
    selected = _get_numeric_choice(tr("search.pick_site"), len(plans), ctx=ctx, retry=True)
    return plans[selected] if selected is not None else None


def request_exploration(sim: Simulator, ctx: UIContext) -> bool:
    names = {entry.language_key: entry.display_name for entry in sim.world.language_engine.language_definitions}
    leader_id = _select_leader(sim, ctx, names)
    if leader_id is None:
        return False
    plan = _select_destination(sim, ctx, names, leader_id)
    if plan is None:
        return False
    return _send_explorer(sim, ctx, plan)


def outing_effect(offer: RepairOuting) -> str:
    if offer.outbound_days_saved is None:
        return tr("search.only_route")
    return tr("search.shortcut", days=offer.outbound_days_saved)


def request_repair_outing(sim: Simulator, ctx: UIContext, outings: list[RepairOuting]) -> bool:
    ctx.out.print_dim(tr("search.crossing_terms"))
    world = sim.world
    last_opening = None
    for i, offer in enumerate(outings, 1):
        plan = offer.plan
        builder = world.get_character_by_id(offer.builder_id)
        leader = world.get_character_by_id(plan.leader_id)
        if not builder or not leader:
            raise ValueError("Missing explorer or road builder")
        if offer.reopening_id != last_opening:
            ctx.out.print_wrapped(tr("search.road_segment", builder=builder.name,
                                     first=world.location_name(offer.leg_origin),
                                     second=world.location_name(offer.leg_destination)))
            last_opening = offer.reopening_id
        effect = outing_effect(offer)
        mode, risk = offer.lowest_hazard()
        ctx.out.print_wrapped(tr("search.crossing_offer", index=i, name=leader.name,
                                 start=world.location_name(plan.travel.route[0]),
                                 destination=world.location_name(plan.destination), effect=effect,
                                 day=plan.travel.outbound + 1, mode=tr(f"choice_{mode}"), risk=risk), indent=2)
    selected = _get_numeric_choice(tr("search.pick_site"), len(outings), ctx=ctx, retry=True)
    if selected is None:
        return False
    offer = outings[selected]
    return _send_explorer(sim, ctx, offer.plan, offer)


def _send_explorer(sim: Simulator, ctx: UIContext, plan: ExplorationPlan, offer: RepairOuting | None = None) -> bool:
    route = " → ".join(sim.world.location_name(site) for site in plan.travel.route)
    ctx.out.print_wrapped(tr("search.route", route=route, stock=plan.travel.budget))
    for option, estimate in (("press_on", plan.swift), ("proceed_cautiously", plan.cautious)):
        if estimate.limit:
            ctx.out.print_wrapped(tr(f"choice_{option}") + "  " + tr(f"choice.blocked_{estimate.limit}"), indent=2)
            continue
        ctx.out.print_wrapped(tr("search.risk", mode=tr(f"choice_{option}"), days=estimate.days,
                                 hazard=estimate.hazard_percent, find=estimate.discovery_percent), indent=2)
    for index, target in enumerate(plan.targets, 1):
        ctx.out.print_line(f"  {index}. {tr(f'search.aim_{target}')}")
    choice = _get_numeric_choice(tr("search.pick_goal"), len(plan.targets), ctx=ctx, retry=True)
    if choice is None:
        return False
    if offer and offer not in repair_outings(sim):
        ctx.out.print_error(tr("search.crossing_changed"))
        return False
    start_exploration(sim, plan, plan.targets[choice])
    return True
