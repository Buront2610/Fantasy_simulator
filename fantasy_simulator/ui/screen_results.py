"""Post-simulation result menu flow."""

from __future__ import annotations

from typing import Any

from ..app.crossroads import can_revisit_opening
from ..i18n import tr
from .event_log_presenter import (
    build_event_log_entries,
    event_log_summary_line,
    render_event_log_entry_lines,
)
from .screen_adventures import (
    _resolve_pending_adventure_choice,
    _show_adventure_details,
    _show_adventure_summaries,
)
from .screen_crossroads import play_opening
from .screen_dashboard import _show_world_dashboard
from .screen_medicine import has_medicine, transport_menu
from .screen_studies import show_studies
from .screen_combat_logs import _show_combat_logs
from .screen_history import (
    _show_location_history,
    _show_monthly_report,
    _show_single_story,
    _show_yearly_report,
)
from .screen_family_tree import _show_family_tree
from .screen_map import _show_world_map
from .screen_persistence import _save_simulation_snapshot
from .screen_roster import _show_roster
from .screen_rumors import _show_rumor_board
from .screen_simulation import Simulator, _advance_daily_live, _advance_days, _advance_simulation
from .screen_watch import show_watch, show_watch_header
from .ui_context import UIContext, _default_ctx


def _confirm_leave_with_unsaved_changes(ctx: UIContext) -> bool:
    choice = ctx.choose_key(
        tr("unsaved_leave_prompt"),
        [
            ("keep_reviewing", tr("unsaved_leave_keep_reviewing")),
            ("exit", tr("unsaved_leave_confirm")),
        ],
        default="1",
    )
    return choice == "exit"


def _result_menu_options(sim: Simulator | None = None) -> list[tuple[str, str]]:
    decision = ("resolve_pending_choice", tr("resolve_pending_choice"))
    if isinstance(sim, Simulator) and can_revisit_opening(sim):
        decision = ("resume_crossroads", tr("crossroads.resume"))
    return [
        ("advance_1_day", tr("advance_1_day")),
        ("advance_daily_live", tr("advance_daily_live")),
        ("advance_1_year", tr("advance_1_year")),
        ("advance_5_years", tr("advance_5_years")),
        ("advance_auto", tr("watch.menu")),
        ("world_dashboard", tr("dashboard_menu")),
        ("yearly_report", tr("yearly_report")),
        ("monthly_report", tr("monthly_report")),
        ("rumor_board", tr("rumor_board_menu")),
        ("world_map", tr("world_map")),
        ("character_roster", tr("character_roster")),
        ("family_tree", tr("family_tree_menu")),
        ("combat_logs", tr("combat_logs_menu")),
        ("event_log_last_30", tr("event_log_last_30")),
        ("full_event_log", tr("full_event_log")),
        ("adventure_summaries", tr("adventure_summaries")),
        ("adventure_details", tr("adventure_details")),
        decision,
        ("save_snapshot", tr("save_snapshot")),
        ("character_story", tr("character_story")),
        ("all_character_stories", tr("all_character_stories")),
        ("simulation_summary", tr("simulation_summary")),
        ("location_history", tr("location_history_menu")),
        ("transport_cargo", tr("medicine.menu" if isinstance(sim, Simulator) and has_medicine(sim) else "cargo.menu")),
        ("studies", tr("study.menu")),
        ("back_to_main", tr("back_to_main")),
    ]


def _show_event_log(sim: Any, ctx: UIContext, last_n: int | None = None) -> None:
    ctx.out.print_line()
    records = list(getattr(sim.world, "event_records", []))
    shown = records[-last_n:] if last_n is not None else records
    title_key = "event_log_last_title" if last_n is not None else "event_log_full_title"
    ctx.out.print_heading(f"  {tr(title_key)}")
    if not shown:
        ctx.out.print_dim(f"  {tr('event_log_empty')}")
        ctx.inp.pause()
        return
    entries = build_event_log_entries(sim, shown)
    ctx.out.print_dim(f"  {event_log_summary_line(entries, total_count=len(records))}")
    previous_date = ""
    for entry in entries:
        include_date_divider = entry.date_label != previous_date
        previous_date = entry.date_label
        for index, line in enumerate(render_event_log_entry_lines(entry, include_date_divider=include_date_divider)):
            if index == 0 and include_date_divider:
                ctx.out.print_highlighted(f"  {line}")
            elif line.startswith("["):
                ctx.out.print_line(f"  {line}")
            else:
                ctx.out.print_dim(f"      {line}")
    ctx.inp.pause()


def _update_dirty_state_for_action(
    action: str, sim: Any, ctx: UIContext, current_dirty: bool = False, *, updates: list[dict[str, Any]] | None = None,
) -> bool | None:
    if action in {"advance_1_day", "advance_daily_live", "advance_1_year", "advance_5_years", "advance_auto"}:
        if sim.get_pending_adventure_choices():
            ctx.out.print_warning(tr("auto_pause_pending_decision"))
            return current_dirty
    if action == "studies":
        return show_studies(sim, ctx) or current_dirty
    if action == "transport_cargo":
        return transport_menu(sim, ctx) or current_dirty
    if action == "advance_1_day":
        _advance_days(sim, 1, ctx=ctx, live=True)
        return True
    if action == "advance_daily_live":
        _advance_daily_live(sim, ctx=ctx)
        return True
    if action == "advance_1_year":
        _advance_simulation(sim, 1, ctx=ctx)
        return True
    if action == "advance_5_years":
        _advance_simulation(sim, 5, ctx=ctx)
        return True
    if action == "advance_auto":
        return show_watch(sim, ctx, updates=updates) or current_dirty
    if action == "resume_crossroads":
        if not can_revisit_opening(sim):
            return current_dirty
        before = sim.elapsed_days
        play_opening(sim, ctx)
        return sim.elapsed_days != before or current_dirty
    if action == "resolve_pending_choice":
        return _resolve_pending_adventure_choice(sim, ctx=ctx) or current_dirty
    if action == "save_snapshot":
        return False if _save_simulation_snapshot(sim, ctx=ctx) else current_dirty
    return None


def _show_result_view(action: str, sim: Any, ctx: UIContext) -> bool:
    if action == "world_dashboard":
        _show_world_dashboard(sim, ctx=ctx)
    elif action == "yearly_report":
        _show_yearly_report(sim, ctx=ctx)
    elif action == "monthly_report":
        _show_monthly_report(sim, ctx=ctx)
    elif action == "rumor_board":
        _show_rumor_board(sim, ctx=ctx)
    elif action == "world_map":
        _show_world_map(sim, ctx=ctx)
    elif action == "character_roster":
        _show_roster(sim.world, ctx=ctx)
    elif action == "family_tree":
        _show_family_tree(sim, ctx=ctx)
    elif action == "combat_logs":
        _show_combat_logs(sim, ctx=ctx)
    elif action == "event_log_last_30":
        _show_event_log(sim, ctx, last_n=30)
    elif action == "full_event_log":
        _show_event_log(sim, ctx)
    elif action == "adventure_summaries":
        _show_adventure_summaries(sim, ctx=ctx)
    elif action == "adventure_details":
        _show_adventure_details(sim, ctx=ctx)
    elif action == "character_story":
        _show_single_story(sim, ctx=ctx)
    elif action == "all_character_stories":
        ctx.out.print_line()
        ctx.out.print_line(sim.get_all_stories())
        ctx.inp.pause()
    elif action == "simulation_summary":
        ctx.out.print_line()
        ctx.out.print_line(sim.get_summary())
        ctx.inp.pause()
    elif action == "location_history":
        _show_location_history(sim.world, ctx=ctx)
    else:
        return False
    return True


def _show_result_context(
    sim: Any, options: list[tuple[str, str]], ctx: UIContext, *, update: dict[str, Any] | None = None,
) -> None:
    numbers = {key: i for i, (key, _) in enumerate(options, 1)}
    if isinstance(sim, Simulator):
        show_watch_header(sim, ctx, numbers["advance_auto"], numbers["studies"], update=update)
    if "resume_crossroads" in numbers:
        ctx.out.print_line(tr("crossroads.revisit", number=numbers["resume_crossroads"], map=numbers["world_map"],
                              save=numbers["save_snapshot"]))
    if not any(run.pending_choice is not None for run in sim.world.active_adventures):
        return
    pending = sim.get_pending_adventure_choices()
    ctx.out.print_warning(tr("choice.prompt_now", year=sim.world.year, month=sim.current_month,
                             day=sim.current_day, count=len(pending), number=numbers["resolve_pending_choice"]))
    for item in pending:
        ctx.out.print_line(f"  {item['character_name']} | {item['prompt']}")
        if "days_until_deadline" in item:
            ctx.out.print_dim(tr("choice.reserves", provisions=item["provisions"],
                                 deadline=item["days_until_deadline"]))


def _show_results(sim: Any, ctx: UIContext | None = None, *, has_unsaved_changes: bool = True) -> None:
    ctx = _default_ctx(ctx)
    out = ctx.out
    updates: list[dict[str, Any]] = []

    while True:
        out.print_line()
        out.print_separator("=")
        out.print_heading(f"  {tr('post_results')}")
        out.print_separator("=")
        options = _result_menu_options(sim)
        # Keep the most recent news and valid next actions in view even on a 24-line terminal.
        out.print_menu(tr("what_to_view"), options)
        _show_result_context(sim, options, ctx, update=updates.pop() if updates else None)
        action = ctx.inp.read_menu_key(options)

        dirty_state = _update_dirty_state_for_action(action, sim, ctx, has_unsaved_changes, updates=updates)
        if dirty_state is not None:
            has_unsaved_changes = dirty_state
            continue
        if _show_result_view(action, sim, ctx):
            continue
        if has_unsaved_changes and not _confirm_leave_with_unsaved_changes(ctx):
            continue
        break
