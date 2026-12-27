"""Adventure-related screen flows."""

from __future__ import annotations

from typing import Any

from ..i18n import tr, tr_term
from ..adventure.detail_projection import adventure_status, local_worksite
from ..adventure.rescue import rescue_dispatch
from ..adventure.roadwork import is_local_repair
from ..world import World
from ..world_event.rendering import render_event_record
from ..world_history.repairs import repair_history
from .combat_log_presenter import combat_log_lines_for_adventure
from .inscription_presenter import repair_history_lines, study_plan
from .presenters import AdventurePresenter
from .screen_input import _get_numeric_choice
from .ui_context import UIContext, _default_ctx
from .view_models import AdventureSummaryView


def _party_display_names(world: World, run: Any, max_shown: int = 3) -> str:
    names = []
    for member_id in run.member_ids:
        character = world.get_character_by_id(member_id)
        if character is not None:
            names.append(character.name)
    if not names:
        names = [run.character_name]
    shown = names[:max_shown]
    label = " & ".join(shown)
    if len(names) > max_shown:
        label += f" +{len(names) - max_shown}"
    return label


def _show_adventure_summaries(sim: Any, ctx: UIContext | None = None) -> None:
    ctx = _default_ctx(ctx)
    out = ctx.out

    runs = list(sim.world.completed_adventures) + list(sim.world.active_adventures)
    out.print_line()
    if not runs:
        out.print_dim(f"  {tr('no_adventures_recorded')}")
        ctx.inp.pause()
        return

    out.print_separator()
    out.print_heading(f"  {tr('adventure_summaries_header')}")
    out.print_separator()
    for i, run in enumerate(runs, 1):
        status = adventure_status(run)
        worksite = local_worksite(sim.world, run)
        origin_name = sim.world.location_name(run.origin)
        dest_name = sim.world.location_name(run.destination)
        leader_display = _party_display_names(sim.world, run) if run.is_party else run.character_name
        policy_label = tr(f"policy_{run.policy}") if run.is_party else ""
        if run.objective is not None:
            policy_label = tr("adventure.plan_label", purpose=tr(f"adventure.purpose_{run.objective.purpose}"),
                              pace=tr(f"adventure.pace_{run.objective.pace}"))
        view = AdventureSummaryView(
            title=leader_display,
            status=status,
            origin=origin_name,
            destination=dest_name,
            policy="" if worksite else policy_label,
            worksite=worksite,
            loot=[tr_term(item) for item in run.loot_summary],
            injury=tr(f'injury_status_{run.injury_status}') if run.injury_status != "none" else "none",
        )
        out.print_line(AdventurePresenter.render_summary_row(i, view))
    out.print_separator()
    ctx.inp.pause()


def _cargo_manifest(world: World, run: Any) -> str:
    cargo = run.objective.cargo
    local_states = {
        "in_transit": "repair.reserved", "delivered": "repair.spent",
        "returned": "repair.unused", "stranded": "repair.interrupted",
    }
    if is_local_repair(run) and cargo.state in local_states:
        state = tr(local_states[cargo.state])
    else:
        state = tr(f"cargo.state_{cargo.state}")
    if cargo.repair is not None:
        if cargo.cautious_work:
            state += tr("repair.cautious_work")
        return tr("repair.manifest", quantity=cargo.quantity, state=state,
                  destination=world.location_name(run.destination), other=world.location_name(cargo.repair.other_end))
    return tr("cargo.manifest", resource=tr(f"assets.kind_{cargo.resource}"), quantity=cargo.quantity, state=state)


def _rescue_detail(world: World, run: Any) -> str:
    goal = run.objective
    if goal is None or goal.purpose != "rescue":
        return ""
    patient = world.get_character_by_id(goal.target_id)
    name = patient.name if patient else goal.target_id
    report = world.get_event_by_id(goal.evidence_event_id) if goal.evidence_event_id else None
    if report and report.location_id:
        return tr("adventure.rescue_report", target=name, location=world.location_name(report.location_id),
                  year=report.year, month=report.month, day=report.day)
    start = rescue_dispatch(world, run)
    if start and start.render_params.get("rescue_site_id") == run.origin:
        return tr("adventure.rescue_local", target=name, location=world.location_name(run.origin))
    return tr("adventure.rescue_unconfirmed", target=name)


def _print_objective_details(world: World, run: Any, ctx: UIContext) -> None:
    if run.objective is None:
        return
    if clue := _rescue_detail(world, run):
        ctx.out.print_line(clue)
    if run.objective.purpose == "study":
        ctx.out.print_line(study_plan(world, run.objective.evidence_event_id, run.objective.study_root))
    if run.objective.cargo is None:
        return
    ctx.out.print_line(_cargo_manifest(world, run))
    if run.objective.cargo.repair:
        for row in repair_history(world):
            if row.work.render_params["adventure_id"] == run.adventure_id:
                for line in repair_history_lines(world, row):
                    ctx.out.print_wrapped(line, indent=2)


def _show_adventure_details(sim: Any, ctx: UIContext | None = None) -> None:
    ctx = _default_ctx(ctx)
    out = ctx.out

    runs = list(sim.world.completed_adventures) + list(sim.world.active_adventures)
    out.print_line()
    if not runs:
        out.print_dim(f"  {tr('no_adventures_to_inspect')}")
        ctx.inp.pause()
        return

    for i, run in enumerate(runs, 1):
        status = adventure_status(run)
        dest_name = local_worksite(sim.world, run) or sim.world.location_name(run.destination)
        out.print_line(f"  {i:>2}. {run.character_name} {tr('at_label')} {dest_name} [{status}]")
    out.print_line()
    idx = _get_numeric_choice(f"  {tr('enter_adventure_number')}", len(runs), ctx=ctx)
    if idx is None:
        return

    run = runs[idx]
    out.print_line()
    out.print_separator()
    out.print_heading(f"  {tr('adventure_detail_header', name=run.character_name)}")
    out.print_separator()
    out.print_line(f"  {tr('id_label'):<11}: {run.adventure_id}")
    route = local_worksite(sim.world, run) or (
        f"{sim.world.location_name(run.origin)} -> {sim.world.location_name(run.destination)}"
    )
    out.print_line(f"  {tr('route'):<11}: {route}")
    if run.is_party:
        member_names = []
        for member_id in run.member_ids:
            character = sim.world.get_character_by_id(member_id)
            if character is not None:
                member_names.append(character.name)
        if not member_names:
            member_names = [run.character_name]
        out.print_line(f"  {tr('party_members_label'):<11}: {', '.join(member_names)}")
        if run.objective is None:
            out.print_line(f"  {tr('party_policy_label'):<11}: {tr(f'policy_{run.policy}')}")
        out.print_line(f"  {tr('party_supply_label'):<11}: {tr(f'supply_{run.supply_state}')}")
    out.print_line(f"  {tr('state'):<11}: {adventure_status(run, include_outcome=False)}")
    _print_objective_details(sim.world, run, ctx)
    out.print_line(
        f"  {tr('outcome'):<11}: {adventure_status(run) if run.outcome else tr('unresolved')}"
    )
    out.print_line(f"  {tr('injury'):<11}: {tr(f'injury_status_{run.injury_status}')}")
    out.print_line(f"  {tr('steps'):<11}: {run.steps_taken}")
    if run.loot_summary:
        out.print_line(
            f"  {tr('discoveries'):<11}: {', '.join(tr_term(item) for item in run.loot_summary)}"
        )
    out.print_line()
    for entry in sim.get_adventure_details(run.adventure_id):
        out.print_line(f"  - {entry}")
    combat_lines = combat_log_lines_for_adventure(run, sim.world)
    if combat_lines:
        out.print_line()
        for entry in combat_lines:
            out.print_line(f"  - {entry}")
    ctx.inp.pause()


def _option_estimate_text(estimate: dict[str, Any]) -> str:
    if estimate["action"] == "wait":
        return tr("choice.route_cut")
    action = tr(f"choice.action_{estimate['action']}")
    text = tr("choice.estimate", action=action, days=estimate["days"], cost=estimate["person_days"],
              remaining=estimate["remaining"])
    if estimate["limit"]:
        return text + " " + tr(f"choice.blocked_{estimate['limit']}")
    if estimate["hazard_percent"] is not None:
        text += " " + tr("choice.hazard", chance=estimate["hazard_percent"])
    if estimate.get("discovery_percent") is not None:
        text += " " + tr("search.chance", chance=estimate["discovery_percent"])
    return text


def _resolve_pending_adventure_choice(sim: Any, ctx: UIContext | None = None) -> bool:
    ctx = _default_ctx(ctx)
    out = ctx.out

    pending = sim.get_pending_adventure_choices()
    out.print_line()
    if not pending:
        out.print_dim(f"  {tr('no_pending_choices')}")
        ctx.inp.pause()
        return False

    for i, item in enumerate(pending, 1):
        options = ", ".join(tr(f"choice_{option}") for option in item["options"])
        default_label = tr(f"choice_{item['default_option']}")
        out.print_line(
            f"  {i:>2}. {item['character_name']} | {item['prompt']} "
            f"[{options}] {tr('choice_default_hint', default_option=default_label)}"
        )
    out.print_line()

    idx = _get_numeric_choice(f"  {tr('enter_pending_choice_number')}", len(pending), ctx=ctx, retry=True)
    if idx is None:
        return False

    resolved = prompt_adventure_option(sim, pending[idx], ctx)
    if resolved is not None:
        ctx.inp.pause()
    return bool(resolved)


def _show_competitors(item: dict[str, Any], ctx: UIContext) -> None:
    for rival in item["competing_searches"]:
        key = "search.already" if rival["confirmed"] else "search.also"
        line = tr(key, name=rival["character_name"], days=rival["earliest_days"])
        for field, template in (("earlier_options", "search.earlier"), ("same_day_options", "search.tied")):
            if rival[field]:
                options = " / ".join(tr(f"choice_{action}") for action in rival[field])
                line += " " + tr(template, options=options)
        ctx.out.print_wrapped(line, indent=2)
    ctx.out.print_dim(tr("search.unique"))


def prompt_adventure_option(sim: Any, item: dict[str, Any], ctx: UIContext) -> bool | None:
    out = ctx.out
    options = item["options"]
    out.print_line()
    out.print_heading(f"  {item['prompt']}")
    if "location_id" in item:
        purpose = item.get("worksite", tr(f"adventure.purpose_{item['purpose']}"))
        if item.get("sought_asset"):
            purpose = tr("search.goal", item=tr(f"assets.kind_{item['sought_asset']}"))
        out.print_line(tr("choice.party", location=sim.world.location_name(item["location_id"]),
                          count=item["party_size"], purpose=purpose))
    if "provisions" in item:
        out.print_line(tr("choice.reserves", provisions=item["provisions"], deadline=item["days_until_deadline"]))
    if item.get("competing_searches"):
        _show_competitors(item, ctx)
    for i, option in enumerate(options, 1):
        default_marker = f" {tr('default_marker')}" if option == item["default_option"] else ""
        out.print_line(f"  {i:>2}. {tr(f'choice_{option}')}{default_marker}")
        effect = item.get("option_effects", {}).get(option)
        if effect:
            out.print_line(f"      {effect}")
        estimate = item.get("option_estimates", {}).get(option)
        if estimate:
            out.print_line(f"      {_option_estimate_text(estimate)}")
    delegate = tr("choice.delegate", option=tr(f"choice_{item['default_option']}"))
    out.print_line(f"  {len(options) + 1:>2}. {delegate}")
    if item.get("default_reason"):
        out.print_line(tr("choice.reason", reason=item["default_reason"]))
    option_idx = _get_numeric_choice(f"  {tr('enter_option_number')}", len(options) + 1, ctx=ctx, retry=True)
    if option_idx is None:
        return None
    chosen_option = options[option_idx] if option_idx < len(options) else None

    run = sim.world.get_adventure_by_id(item["adventure_id"])
    prior = len(run.related_event_ids) if run is not None else 0
    resolved = sim.resolve_adventure_choice(
        item["adventure_id"], option=chosen_option,
        choice_id=item["choice_id"], expected_revision=item["expected_revision"],
    )
    out.print_line()
    if not resolved:
        out.print_error(f"  {tr('choice.changed')}")
        return False
    facts = [sim.world.get_event_by_id(ref) for ref in run.related_event_ids[prior:]]
    if any(event is not None and event.kind == "adventure_choice" for event in facts):
        out.print_success(f"  {tr('choice_resolved')}")
    else:
        for event in facts:
            if event is not None:
                out.print_warning(f"  {render_event_record(event, world=sim.world)}")
    return True
