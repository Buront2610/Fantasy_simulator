"""A short opening on the ordinary timeline, with no second save format."""

from __future__ import annotations

import argparse

from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER
from ..i18n import set_locale, tr
from ..app.archive_visits import archive_visits
from ..app.medicine_opening import new_medicine
from ..app.crossroads import (
    JOURNEYS, LEGACY_YEARS, OPENING_DAYS,
    crossroads_legacy, new_crossroads, opening_hazards, opening_repairs, opening_surveys,
    opening_work_orders, send_mira,
)
from ..app.inscription_studies import study_inscription
from ..app.transport_plans import RepairForecast, SurveyRepair, WorkHazards, start_survey_repair
from ..app.writers import writer_history
from ..world_event.rendering import render_event_record
from .chronicle_eras import FOLLOW_YEARS, advance_to_year
from .inscription_presenter import inscription_lines, lesson_word, repair_loan_lines, survey_hint
from .screen_adventures import prompt_adventure_option
from .screen_cargo import repair_lines, risk_percent, show_cautious_work, work_plan
from .screen_chronicles import show_chronicles
from .screen_medicine import play_medicine, transport_menu
from .screen_input import _get_numeric_choice
from .screen_simulation import Simulator, read_snapshot
from .screen_studies import print_writer_history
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
        "adventure_retreated", "adventure_repair_cancelled", "adventure_work_ended", "adventure_choice",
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


def _name(sim: Simulator, key: str) -> str:
    actor = sim.world.get_character_by_id(key)
    if not actor:
        raise ValueError(f"Missing courier {key}")
    return actor.name


def _show_plan(sim: Simulator, ctx: UIContext, number: int, plan: RepairForecast, risk: float | None,
               opening: int) -> None:
    site = sim.world.location_name(plan.order.destination)
    if not plan.waiting:
        ctx.out.print_line(f"{number}. " + repair_lines(sim.world, plan)[0])
    for party in plan.waiting:
        home = party.home_day(opening)
        ctx.out.print_line(f"{number}. " + tr("crossroads.route", name=party.name, site=site,
                                              risk=risk_percent(risk)))
        if not party.days_left:
            line = tr("repair.today")
        elif home is None:
            line = tr("crossroads.too_late", due=party.days_left, opens=opening)
        else:
            line = tr("crossroads.days", due=party.days_left, opens=opening, home=tr("repair.arrival", day=home))
        ctx.out.print_dim("   " + line)


def _compare(sim: Simulator, ctx: UIContext, plans: list[RepairForecast], risks: list[WorkHazards],
             careful: list[SurveyRepair]) -> None:
    """Stay in inspection mode until an explicit return. No input here buys a road."""
    while True:
        index = _get_numeric_choice(tr("crossroads.review", count=len(plans)), len(plans), ctx, retry=True)
        if index is None:
            return
        plan = plans[index]
        title, *details = repair_lines(sim.world, plan, include_opening=False)
        ctx.out.print_line(f"{index + 1}. {title}")
        ctx.out.print_line(tr("crossroads.risk_scope"))
        ctx.out.print_line(work_plan(plan, risks[index]))
        for detail in details:
            ctx.out.print_line(detail)
        for offer in careful:
            if offer.forecast.order == plan.order:
                work = offer.cautious_work
                ctx.out.print_line(tr("crossroads.survey_estimate", day=work.transport.objective_day,
                                      risk=risk_percent(work.hazard_percent)))


def _show_work_orders(sim: Simulator, ctx: UIContext, offers: list[SurveyRepair], first: int) -> None:
    if not offers:
        return
    ctx.out.print_dim(tr("crossroads.survey_order"))
    for number, offer in enumerate(offers, first):
        if offer.forecast.waiting:
            work = offer.cautious_work
            _show_plan(sim, ctx, number, offer.forecast, work.hazard_percent, work.transport.objective_day)
        else:
            show_cautious_work(sim, ctx, [offer], number)


def _pick_action(sim: Simulator, ctx: UIContext, plans: list[RepairForecast]) -> int | SurveyRepair | None:
    out = ctx.out
    surveys = opening_surveys(sim)
    careful = opening_work_orders(sim, plans)
    risks = [opening_hazards(sim, plan) for plan in plans]
    review = len(plans) + 2 + len(surveys)
    while True:
        out.print_line()
        out.print_heading(tr("crossroads.stock", name=_name(sim, "mira"), silver=ROAD_SILVER))
        out.print_dim(tr("crossroads.estimate"))
        for i, plan in enumerate(plans, 1):
            _show_plan(sim, ctx, i, plan, risks[i - 1].uninterrupted, plan.opening_day())
        out.print_line(f"{len(plans) + 1}. " + tr("crossroads.wait", days=OPENING_DAYS))
        for number, option in enumerate(surveys, len(plans) + 2):
            if option.clue_root:
                word = lesson_word(option.reading, option.clue_root)
                out.print_line(f"{number}. " + tr("crossroads.inspect", name=_name(sim, option.reader_id), word=word))
        out.print_line(f"{review}. " + tr("crossroads.details"))
        _show_work_orders(sim, ctx, careful, review + 1)
        index = _get_numeric_choice(tr("crossroads.prompt"), review + len(careful), ctx, retry=True)
        if index is not None and index >= review:
            return careful[index - review]
        if index != review - 1:
            break
        _compare(sim, ctx, plans, risks, careful)
    if index is not None and index > len(plans):
        study = study_inscription(sim, surveys[index - len(plans) - 1])
        out.print_line(render_event_record(study, world=sim.world))
    return index


def play_opening(sim: Simulator, ctx: UIContext) -> None:
    """Blank always hands off at the current tick, even in the middle of a trip."""
    out = ctx.out
    out.print_heading(tr("crossroads.title"))
    out.print_line(tr("crossroads.open"))
    out.print_line(tr("crossroads.people", first=_name(sim, "tess"), second=_name(sim, "ivo")))
    clues = {option.reader_id: option for option in opening_surveys(sim)}
    for key, _, _ in JOURNEYS:
        _show_letter(sim, ctx, key)
        option = clues.get(key)
        if option and option.clue_root:
            out.print_dim("   " + survey_hint(sim.world, option.reading, option.clue_root, option.arrival_id))
    while not sim.get_pending_adventure_choices():
        plans = opening_repairs(sim)
        if not plans:
            # The survey took a day. Mira can leave the depot before the answer arrives.
            carrier = sim.world.get_character_by_id("mira")
            if carrier and carrier.alive:
                site = sim.world.character_presence_location_id(carrier)
                if site:
                    out.print_line(tr("crossroads.where", name=carrier.name, site=sim.world.location_name(site)))
            out.print_wrapped(tr("crossroads.unavailable"))
            ctx.inp.pause()
            return
        index = _pick_action(sim, ctx, plans)
        if index is None:
            return
        if isinstance(index, SurveyRepair) or index <= len(plans):
            break
    else:
        return
    start, first_event = sim.elapsed_days, len(sim.world.event_records)
    shipment = None
    if isinstance(index, SurveyRepair):
        shipment = start_survey_repair(sim, index, cautious_work=True).adventure_id
    elif index < len(plans):
        order = plans[index].order
        shipment = send_mira(sim, order).adventure_id
    _follow_days(sim, ctx, OPENING_DAYS)
    _news(sim, ctx, start, first_event, shipment)


def _show_legacy(sim: Simulator, ctx: UIContext) -> None:
    """Introduce the surviving copy using this world's events and custody records."""
    world, out = sim.world, ctx.out
    out.print_heading(tr("crossroads.legacy.title", year=world.year))
    visits = [v for v in archive_visits(sim) if v.recovery_operation]
    visit = visits[0] if visits else None
    if visit is None:
        out.print_dim(tr("crossroads.legacy.other"))
        return
    note = world.get_event_by_id(visit.note_id)
    children = [world.get_character_by_id(v.student_id) for v in visits if v.note_id == visit.note_id]
    if not note or None in children:
        raise ValueError("Missing family archive participants")
    if not note.primary_actor_id:
        raise ValueError("Missing archive writer")
    print_writer_history(sim, ctx, writer_history(sim, note.primary_actor_id))
    out.print_line(tr("crossroads.legacy.copy", writer=note.render_params["reader"], year=note.year,
                      students=", ".join(child.name for child in children if child),
                      site=world.location_name(visit.destination)))
    out.print_dim(tr("crossroads.legacy.next", study=tr("study.menu"), watch=tr("watch.menu")))


def _centuries(ctx: UIContext) -> Simulator:
    ctx.out.print_line(tr("chronicle.simulate"))
    sim = crossroads_legacy()
    advance_to_year(sim, ctx, sim.world.language_origin_year + FOLLOW_YEARS)
    return sim


def start_crossroads(argv: list[str], ctx: UIContext) -> Simulator:
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--lang", choices=("ja", "en"), default="ja")
    locale, _ = parser.parse_known_args(argv)
    set_locale(locale.lang)
    parser = argparse.ArgumentParser(description=tr("crossroads.title"), allow_abbrev=False)
    parser.add_argument("--lang", choices=("ja", "en"), default="ja", help=tr("crossroads.lang"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy", action="store_true", help=tr("crossroads.legacy.help", years=LEGACY_YEARS))
    mode.add_argument("--chronicles", nargs="?", const="", metavar="SAVE", help=tr("chronicle.start"))
    mode.add_argument("--medicine", nargs="?", const="", metavar="SAVE", help=tr("medicine.start"))
    args = parser.parse_args(argv)
    if args.chronicles is not None or args.medicine is not None:
        path = args.medicine or args.chronicles
        if path:
            game, error = read_snapshot(path, restore_locale=False)
            if game is None:
                parser.error(error)
        elif args.medicine is not None:
            game = new_medicine()
        else:
            game = _centuries(ctx)
        if args.medicine is not None:
            requests = game.world.get_events_by_kind("medicine_requested")
            if len(requests) == 1:
                play_medicine(game, ctx, requests[0])
            else:
                transport_menu(game, ctx)
            return game
        ctx.out.print_dim(tr("chronicle.opening"))
        show_chronicles(game, ctx)
        return game
    if args.legacy:
        ctx.out.print_line(tr("crossroads.legacy.wait", years=LEGACY_YEARS))
        sim = crossroads_legacy()
        _show_legacy(sim, ctx)
        return sim
    sim = new_crossroads()
    play_opening(sim, ctx)
    return sim
