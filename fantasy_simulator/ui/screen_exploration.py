"""Preview an explorer, destination and search order. Only the last input dispatches anyone."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..adventure.roles import aptitude
from ..i18n import tr, tr_term
from ..simulation.exploration import ExplorationPlan, exploration_leaders, exploration_options, start_exploration
from .screen_input import _get_numeric_choice

if TYPE_CHECKING:
    from ..simulation import Simulator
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
    for index, plan in enumerate(plans, 1):
        language = tr("search.no_language")
        if plan.language_key:
            language = tr("search.language", language=names.get(plan.language_key, plan.language_key),
                          skill=plan.proficiency)
        targets = " / ".join(tr(f"assets.kind_{item}") for item in plan.targets)
        ctx.out.print_wrapped(tr("search.site", index=index, site=sim.world.location_name(plan.destination),
                                 day=1 + plan.travel.outbound, back=plan.travel.returning,
                                 language=language, targets=targets), indent=2)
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
    route = " → ".join(sim.world.location_name(site) for site in plan.travel.route)
    ctx.out.print_wrapped(tr("search.route", route=route, stock=plan.travel.budget))
    for option, estimate in (("press_on", plan.swift), ("proceed_cautiously", plan.cautious)):
        ctx.out.print_wrapped(tr("search.risk", mode=tr(f"choice_{option}"), days=estimate.days,
                                 hazard=estimate.hazard_percent, find=estimate.discovery_percent), indent=2)
    for index, target in enumerate(plan.targets, 1):
        ctx.out.print_line(f"  {index}. {tr(f'search.aim_{target}')}")
    choice = _get_numeric_choice(tr("search.pick_goal"), len(plan.targets), ctx=ctx, retry=True)
    if choice is None:
        return False
    start_exploration(sim, plan, plan.targets[choice])
    return True
