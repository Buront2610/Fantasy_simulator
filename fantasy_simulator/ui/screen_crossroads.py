"""A short opening on the ordinary timeline, with no second save format."""

from __future__ import annotations

import argparse

from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER
from ..i18n import set_locale, tr
from .screen_simulation import Simulator
from ..app.archive_visits import archive_visits
from ..app.crossroads import (
    JOURNEYS, LEGACY_YEARS, OPENING_DAYS,
    crossroads_legacy, new_crossroads, opening_repairs, opening_surveys, send_mira,
)
from ..app.inscription_studies import study_inscription
from ..app.transport_plans import RepairForecast
from ..world_event.rendering import render_event_record
from .inscription_presenter import inscription_lines, repair_loan_lines
from .screen_adventures import prompt_adventure_option
from .screen_cargo import repair_lines
from .screen_input import _get_numeric_choice
from .ui_context import UIContext


def _show_letter(sim: Simulator, ctx: UIContext, key: str, *, reread: bool = False) -> None:
    actor = sim.world.get_character_by_id(key)
    source = next(target for courier, _, target in JOURNEYS if courier == key)
    item = sim.world.assets.artifacts[f"artifact:{source}:lore"]
    if not actor or not actor.alive or item.custodian != AssetRef("character", key):
        return
    if reread:
        ctx.out.print_line(tr("crossroads.read", name=actor.name))
    ctx.out.print_line(tr("crossroads.letter", name=actor.name, surface=item.inscription))
    for line in inscription_lines(sim.world, item, item.custodian)[1:]:
        ctx.out.print_dim(f"   {line}")


def _follow_days(sim: Simulator, ctx: UIContext, days: int) -> None:
    target = sim.elapsed_days + days
    while sim.elapsed_days < target:
        sim.advance_until_decision(target - sim.elapsed_days)
        if sim.elapsed_days >= target:
            break
        pending = sim.get_pending_adventure_choices()
        if not pending or not prompt_adventure_option(sim, pending[0], ctx):
            break


def _news(sim: Simulator, ctx: UIContext, start: int, first_event: int, shipment: str | None) -> None:
    out = ctx.out
    heading = "crossroads.stop" if sim.get_pending_adventure_choices() else "crossroads.after"
    out.print_heading(tr(heading, days=sim.elapsed_days - start))
    reread = []
    kinds = (
        "route_reopened", "adventure_road_repaired", "adventure_repaired_crossing",
        "adventure_injured", "adventure_death", "adventure_cargo_returned", "adventure_cargo_missing",
        "adventure_retreated", "adventure_repair_cancelled", "adventure_choice",
    )
    for event in sim.world.event_records[first_event:]:
        if event.kind not in kinds and event.summary_key != "summary_adventure_stranded":
            continue
        line = render_event_record(event, world=sim.world)
        if event.kind == "route_reopened":
            if any(cause.kind == "adventure_road_repaired" for cause in sim.world.get_event_causes(event.record_id)):
                continue  # The repair already names both endpoints and the person responsible.
            line = tr("crossroads.other_road", news=line)
        out.print_line(tr("crossroads.day", day=event.absolute_day - start, news=line))
        if event.kind == "adventure_repaired_crossing" and event.primary_actor_id in ("tess", "ivo"):
            reread.append(event.primary_actor_id)
    if shipment:
        returned = sim.world.assets.operations.get(f"cargo:{shipment}:return")
        if returned:
            out.print_line(tr("crossroads.returned", silver=returned["quantity"],
                              site=sim.world.location_name(returned["new_holder"]["id"])))
        for line in repair_loan_lines(sim.world, shipment):
            out.print_line(line)
    for key in reread:
        _show_letter(sim, ctx, key, reread=True)
    out.print_dim(tr("crossroads.next"))


def _pick_action(sim: Simulator, ctx: UIContext, plans: list[RepairForecast]) -> int | None:
    out = ctx.out
    surveys = opening_surveys(sim)
    out.print_line()
    out.print_heading(tr("crossroads.stock", name=tr("crossroads.mira"), silver=ROAD_SILVER))
    for i, plan in enumerate(plans, 1):
        headline, *details = repair_lines(sim.world, plan)
        out.print_line(f"{i}. {headline}")
        for detail in details:
            out.print_line(f"   {detail}")
    out.print_line(f"{len(plans) + 1}. {tr('crossroads.wait')}")
    for number, option in enumerate(surveys, len(plans) + 2):
        actor = sim.world.get_character_by_id(option.reader_id)
        if actor:
            out.print_line(f"{number}. " + tr("crossroads.inspect", name=actor.name,
                                              site=sim.world.location_name(option.site_id)))
    index = _get_numeric_choice(tr("crossroads.prompt"), len(plans) + 1 + len(surveys), ctx, retry=True)
    if index is not None and index > len(plans):
        study = study_inscription(sim, surveys[index - len(plans) - 1])
        out.print_line(render_event_record(study, world=sim.world))
    return index


def play_opening(sim: Simulator, ctx: UIContext) -> None:
    """Blank always hands off at the current tick, even in the middle of a trip."""
    out = ctx.out
    out.print_heading(tr("crossroads.title"))
    out.print_line(tr("crossroads.open"))
    out.print_line(tr("crossroads.people", first=tr("crossroads.tess"), second=tr("crossroads.ivo")))
    for key, _, _ in JOURNEYS:
        _show_letter(sim, ctx, key)
    while not sim.get_pending_adventure_choices():
        plans = opening_repairs(sim)
        index = _pick_action(sim, ctx, plans)
        if index is None:
            return
        if index <= len(plans):
            break
    else:
        return
    start, first_event = sim.elapsed_days, len(sim.world.event_records)
    shipment = None
    if index < len(plans):
        order = plans[index].order
        shipment = send_mira(sim, order).adventure_id
    _follow_days(sim, ctx, OPENING_DAYS)
    _news(sim, ctx, start, first_event, shipment)


def _show_legacy(sim: Simulator, ctx: UIContext) -> None:
    """Introduce the surviving copy using this world's events and custody records."""
    world, out = sim.world, ctx.out
    out.print_heading(tr("crossroads.legacy.title", year=world.year))
    visit = next((v for v in archive_visits(sim) if v.recovery_operation), None)
    if visit is None:
        out.print_dim(tr("crossroads.legacy.other"))
        return
    note = world.get_event_by_id(visit.note_id)
    student = world.get_character_by_id(visit.student_id)
    if not note or not student:
        raise ValueError("Missing family archive participants")
    writer = note.primary_actor_id
    seen = set()
    for event in world.event_records:
        key = (event.kind, event.primary_actor_id)
        if key in seen:
            continue
        if (key == ("adventure_road_repaired", "mira")
                or key == ("adventure_rescued", "tess") and writer in event.secondary_actor_ids
                or key == ("adventure_rescued", writer) and "mira" in event.secondary_actor_ids
                or key == ("marriage", writer) or key == ("birth", student.char_id)
                or key in (("death", writer), ("adventure_death", writer))):
            seen.add(key)
            out.print_line(tr("crossroads.legacy.entry", year=event.year, news=render_event_record(event, world=world)))
    out.print_line(tr("crossroads.legacy.copy", writer=note.render_params["reader"], year=note.year,
                      student=student.name, site=world.location_name(visit.destination)))
    out.print_dim(tr("crossroads.legacy.next", study=tr("study.menu"), watch=tr("watch.menu")))


def start_crossroads(argv: list[str], ctx: UIContext) -> Simulator:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--lang", choices=("ja", "en"), default="ja")
    locale, _ = parser.parse_known_args(argv)
    set_locale(locale.lang)
    parser = argparse.ArgumentParser(description=tr("crossroads.title"), allow_abbrev=False)
    parser.add_argument("--lang", choices=("ja", "en"), default="ja", help=tr("crossroads.lang"))
    parser.add_argument("--legacy", action="store_true", help=tr("crossroads.legacy.help", years=LEGACY_YEARS))
    if parser.parse_args(argv).legacy:
        ctx.out.print_line(tr("crossroads.legacy.wait", years=LEGACY_YEARS))
        sim = crossroads_legacy()
        _show_legacy(sim, ctx)
        return sim
    sim = new_crossroads()
    play_opening(sim, ctx)
    return sim
