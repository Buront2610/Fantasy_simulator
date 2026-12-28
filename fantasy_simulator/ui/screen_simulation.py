"""Simulation construction and advancement helpers for CLI screens."""

from __future__ import annotations

import time
from typing import Any

from ..app.campaign import campaign_world
from ..adventure.detail_projection import adventure_status, local_worksite
from ..i18n import tr
from ..persistence import load_simulation_with_reason
from ..simulation import Simulator as Simulator
from ..world import World
from .event_log_presenter import render_live_event_lines
from .ui_context import UIContext, _default_ctx


LIVE_LOG_DELAY_SECONDS = 0.08


def read_snapshot(path: str, *, restore_locale: bool = True) -> tuple[Simulator | None, str]:
    """Keep CLI language overrides and normal in-game loading on the same error path."""
    sim, reason = load_simulation_with_reason(path, restore_locale=restore_locale)
    error = tr("load_failed", error=tr(f"load_error_{reason}")) if reason else ""
    return sim, error


def _build_default_world(num_characters: int = 12, seed: int | None = None) -> World:
    return campaign_world(num_characters, seed)


def _run_simulation(
    world: World, years: int, ctx: UIContext | None = None, *, interactive: bool = False, seed: int | None = None,
) -> Simulator:
    ctx = _default_ctx(ctx)
    sim = Simulator(world, events_per_year=8, world_changes_per_year=1, seed=seed)
    if years == 0:
        return sim
    out = ctx.out
    out.print_line()
    out.print_heading(f"  {tr('running_simulation_details', years=years, events=8)}")
    for _ in range(years):
        if interactive:
            sim.advance_until_decision(world.days_per_year)
            if sim.get_pending_adventure_choices():
                return sim
        else:
            sim.advance_years(1)
        alive = sum(1 for c in world.characters if c.alive)
        out.print_line(
            f"  {tr('year_label')} {world.year}  |  {out.format_status(str(alive), True)} {tr('alive')}"
        )
    out.print_success(f"  {tr('simulation_complete')}")
    return sim


def _advance_simulation(sim: Simulator, years: int, ctx: UIContext | None = None) -> None:
    if years <= 0:
        return
    ctx = _default_ctx(ctx)
    out = ctx.out

    out.print_line()
    out.print_heading(f"  {tr('advancing_simulation_years', years=years)}")
    for _ in range(years):
        sim.advance_until_decision(sim.world.days_per_year)
        pending = len(sim.get_pending_adventure_choices())
        if pending:
            out.print_warning(tr("auto_pause_pending_decision"))
            return
        alive = sum(1 for c in sim.world.characters if c.alive)
        out.print_line(
            f"  {tr('year_label')} {sim.world.year}  |  "
            f"{out.format_status(str(alive), True)} {tr('alive')}  |  "
            f"{pending} {tr('pending_choices')}"
        )
    out.print_success(f"  {tr('simulation_advanced_to_year', year=sim.world.year)}")


def _advance_days(
    sim: Simulator,
    days: int,
    ctx: UIContext | None = None,
    *,
    live: bool = False,
    delay_seconds: float = 0.0,
) -> None:
    if days <= 0:
        return
    ctx = _default_ctx(ctx)
    out = ctx.out

    out.print_line()
    out.print_heading(f"  {tr('advancing_simulation_days', days=days)}")
    for _ in range(days):
        if sim.get_pending_adventure_choices():
            out.print_warning(tr("auto_pause_pending_decision"))
            return
        year = sim.world.year
        month = sim.current_month
        day = sim.current_day
        before_events = len(sim.world.event_records)
        before_adventures = _adventure_stream_markers(sim)
        sim.advance_days(1)
        new_events = len(sim.world.event_records) - before_events
        if live:
            out.print_line(_daily_progress_line(sim, year, month, day, new_events))
            _print_daily_event_stream(sim, before_events, ctx=ctx, delay_seconds=delay_seconds)
            _print_daily_adventure_stream(sim, before_adventures, ctx=ctx, delay_seconds=delay_seconds)
            if delay_seconds > 0:
                time.sleep(delay_seconds)
    if not live:
        alive = sum(1 for c in sim.world.characters if c.alive)
        pending = len(sim.get_pending_adventure_choices())
        out.print_line(
            f"  {_simulation_date_label(sim, sim.world.year, sim.current_month, sim.current_day)}  |  "
            f"{out.format_status(str(alive), True)} {tr('alive')}  |  "
            f"{pending} {tr('pending_choices')}"
        )
    out.print_success(
        f"  {tr('simulation_advanced_to_date', date=_simulation_date_label(sim, sim.world.year, sim.current_month, sim.current_day))}"  # noqa: E501
    )


def _advance_daily_live(sim: Simulator, ctx: UIContext | None = None, *, days: int = 30) -> None:
    """Advance a short window one day at a time, printing each tick."""
    _advance_days(sim, days, ctx=ctx, live=True, delay_seconds=LIVE_LOG_DELAY_SECONDS)


def _daily_progress_line(sim: Simulator, year: int, month: int, day: int, new_events: int) -> str:
    alive = sum(1 for c in sim.world.characters if c.alive)
    pending = len(sim.get_pending_adventure_choices())
    return (
        f"  {tr('daily_tick_line', date=_simulation_date_label(sim, year, month, day), events=new_events)}  |  "
        f"{sim.world.name}  |  {alive} {tr('alive')}  |  {pending} {tr('pending_choices')}"
    )


def _print_daily_event_stream(
    sim: Simulator,
    start_index: int,
    ctx: UIContext,
    *,
    delay_seconds: float,
) -> None:
    new_records = sim.world.event_records[start_index:]
    if not new_records:
        ctx.out.print_dim(f"    {tr('live_event_stream_no_major_events')}")
        return
    for line in render_live_event_lines(sim, new_records):
        ctx.out.print_dim(f"    {line}")
        if delay_seconds > 0:
            time.sleep(delay_seconds)


def _adventure_stream_markers(sim: Simulator) -> dict[str, tuple[int, int, str]]:
    markers: dict[str, tuple[int, int, str]] = {}
    for run in getattr(sim.world, "active_adventures", []):
        markers[str(getattr(run, "adventure_id", ""))] = (
            len(getattr(run, "summary_log", [])),
            len(getattr(run, "detail_log", [])),
            str(getattr(run, "state", "")),
        )
    return markers


def _print_daily_adventure_stream(
    sim: Simulator,
    before_markers: dict[str, tuple[int, int, str]],
    ctx: UIContext,
    *,
    delay_seconds: float,
) -> None:
    lines = _daily_adventure_stream_lines(sim, before_markers)
    for line in lines[:4]:
        ctx.out.print_dim(f"    {line}")
        if delay_seconds > 0:
            time.sleep(delay_seconds)


def _daily_adventure_stream_lines(
    sim: Simulator,
    before_markers: dict[str, tuple[int, int, str]],
) -> list[str]:
    lines: list[str] = []
    for run in getattr(sim.world, "active_adventures", []):
        adventure_id = str(getattr(run, "adventure_id", ""))
        before_summary, _before_detail, before_state = before_markers.get(adventure_id, (0, 0, ""))
        summary_log = list(getattr(run, "summary_log", []))
        if len(summary_log) > before_summary:
            for summary in summary_log[before_summary:]:
                lines.append(tr("live_adventure_progress", name=getattr(run, "character_name", "-"), summary=summary))
            continue
        if before_state != str(getattr(run, "state", "")):
            lines.append(_live_adventure_status_line(sim, run))
    if not lines:
        for run in list(getattr(sim.world, "active_adventures", []))[:2]:
            lines.append(_live_adventure_status_line(sim, run))
    return lines


def _live_adventure_status_line(sim: Simulator, run: object) -> str:
    state = getattr(run, "state", None)
    supply = getattr(run, "supply_state", None)
    target = getattr(run, "origin" if state == "returning" else "destination", None)
    if worksite := local_worksite(sim.world, run):
        return tr("repair.live", name=getattr(run, "character_name", "-"), site=worksite,
                  state=adventure_status(run))
    return tr(
        "live_adventure_travel" if state in ("traveling", "returning") else "live_adventure_status",
        name=getattr(run, "character_name", "-"),
        state=tr(f"state_{state}") if state else "-",
        destination=sim.world.location_name(target) if target else tr("combat_log_unknown"),
        steps=getattr(run, "steps_taken", 0),
        supply=tr(f"supply_{supply}") if supply else "-",
    )


def _simulation_date_label(sim: Simulator, year: int, month: int, day: int) -> str:
    month_name = sim.world.month_display_name_for_date(year, month, day)
    return tr("simulation_date_label", year=year, month=month_name, day=day)


def _format_auto_pause_context(pause_context: dict[str, Any]) -> str:
    actor = pause_context.get("character", "")
    location = pause_context.get("location", "")
    if actor and location:
        return tr("auto_pause_context", actor=actor, location=location)
    if location:
        return tr("auto_pause_context_location", location=location)
    if actor:
        return tr("auto_pause_context_actor", actor=actor)
    return ""


def _route_target_label(world: Any, route_id: str) -> str:
    for route in getattr(world, "routes", []):
        if getattr(route, "route_id", "") != route_id:
            continue
        from_id = getattr(route, "from_site_id", "")
        to_id = getattr(route, "to_site_id", "")
        if hasattr(world, "location_name") and from_id and to_id:
            return f"{world.location_name(from_id)} - {world.location_name(to_id)}"
        return route_id
    return route_id


def _format_auto_pause_action_target(world: Any, action: dict[str, Any]) -> str:
    target_type = action.get("target_type", "")
    target_id = action.get("target_id", "")
    if not target_type or not target_id:
        return ""
    if target_type == "location" and hasattr(world, "location_name"):
        target = world.location_name(target_id)
    elif target_type == "route":
        target = _route_target_label(world, target_id)
    else:
        target = str(target_id)
    return tr(f"auto_pause_action_target_{target_type}", target=target)


def _advance_auto(sim: Simulator, ctx: UIContext | None = None) -> None:
    """Run simulation until auto-pause triggers (design doc section 4.4)."""
    ctx = _default_ctx(ctx)
    out = ctx.out

    out.print_line()
    out.print_heading(f"  {tr('advancing_auto')}")
    result = sim.advance_until_pause(max_years=12)
    months = result["months_advanced"]
    reason = result["pause_reason"]
    alive = sum(1 for c in sim.world.characters if c.alive)
    pending = len(sim.get_pending_adventure_choices())
    out.print_line(
        f"  {tr('year_label')} {sim.world.year}  |  "
        f"{out.format_status(str(alive), True)} {tr('alive')}  |  "
        f"{pending} {tr('pending_choices')}"
    )
    reason_key = f"auto_pause_{reason}"
    reason_text = tr(reason_key)
    supplemental = result.get("supplemental_reasons", [])
    pause_context = result.get("pause_context", {})
    years = months // sim.world.months_per_year
    remainder_months = months % sim.world.months_per_year
    if remainder_months == 0:
        out.print_warning(f"  {tr('auto_paused_after', years=years)}: {reason_text}")
    else:
        out.print_warning(
            f"  {tr('auto_paused_after_months', years=years, months=remainder_months)}: {reason_text}"
        )
    context_text = _format_auto_pause_context(pause_context)
    if context_text:
        out.print_dim(f"  {context_text}")
    subreasons = result.get("pause_subreasons", [])
    if subreasons:
        out.print_dim(f"  {tr('auto_pause_subreasons')}")
        for item in subreasons[:3]:
            subreason_key = item.get("key", "auto_window_elapsed")
            actor = item.get("character", "-") or "-"
            location = item.get("location", "-") or "-"
            out.print_dim(
                f"    - {tr(f'auto_pause_subreason_{subreason_key}', actor=actor, location=location)}"
            )
    if supplemental:
        extras = ", ".join(tr(f"auto_pause_{r}") for r in supplemental[:3])
        out.print_dim(f"  {tr('auto_pause_supplemental', reasons=extras)}")
    recommendations = result.get("recommended_actions", [])
    if recommendations:
        out.print_dim(f"  {tr('auto_pause_recommendations')}")
        for item in recommendations[:3]:
            action_key = item.get("key", "review_recent_events")
            actor = item.get("character", "-") or "-"
            location = item.get("location", "-") or "-"
            target_text = _format_auto_pause_action_target(sim.world, item)
            suffix = f" ({target_text})" if target_text else ""
            out.print_dim(
                f"    - {tr(f'auto_pause_recommendation_{action_key}', actor=actor, location=location)}{suffix}"
            )
