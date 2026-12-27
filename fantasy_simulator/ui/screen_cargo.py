"""Request physical transport of resources owned by the selected carrier."""

from typing import Any

from ..adventure.constants import CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY
from ..adventure.roadwork import LAND_LINKS, available_repairs
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..i18n import tr
from ..app.transport_plans import (
    RepairForecast, SurveyRepair, WorkHazards, cargo_destinations, cargo_options as _cargo_options,
    repair_hazards, start_survey_repair,
)
from ..world_history.repairs import repair_history
from .inscription_presenter import repair_history_lines
from .screen_input import _get_numeric_choice
from .ui_context import UIContext


def repair_lines(world: Any, forecast: RepairForecast, *, include_opening: bool = True) -> list[str]:
    order = forecast.order
    effect = (tr("repair.reconnect", direct=forecast.direct) if forecast.detour is None
              else tr("repair.compare", direct=forecast.direct, detour=forecast.detour))
    label = "repair.local_option" if forecast.transport.on_site else "repair.option"
    lines = [tr(label, destination=world.location_name(order.destination), day=forecast.opening_day(),
                other=world.location_name(order.other_end), quantity=ROAD_SILVER, effect=effect)]
    for party in forecast.waiting:
        cutoff = tr("repair.deadline", day=party.days_left) if party.days_left else tr("repair.today")
        earliest = forecast.opening_day()
        quick = forecast.opening_day(CHOICE_PRESS_ON)
        careful = forecast.opening_day(CHOICE_PROCEED_CAUTIOUSLY)
        lines.append(tr("repair.waiting", name=party.name, site=world.location_name(party.site_id),
                        home=world.location_name(party.home_id), cutoff=cutoff,
                        outlook=tr("repair.in_time" if party.in_time else "repair.late")))
        if include_opening:
            lines.append(tr("repair.opening", earliest=earliest, quick=quick, careful=careful))
            include_opening = False
        if party.in_time:
            days = [party.home_day(day) for day in (earliest, quick, careful)]
            values = [tr("repair.arrival", day=day) if day else tr("repair.missed") for day in days]
            lines.append(tr("repair.home", name=party.name, earliest=values[0], quick=values[1], careful=values[2]))
    return lines


def _choose_destination(sim: Any, ctx: UIContext, carrier: Any, resource: str,
                        available: int) -> tuple[str, RepairOrder | None] | None:
    destinations, repairs = cargo_destinations(sim.world, carrier, resource, available)
    if not destinations and not repairs:
        ctx.out.print_warning(tr("cargo.no_route"))
        return None
    for index, site in enumerate(destinations, 1):
        ctx.out.print_line(f"{index}. {sim.world.location_name(site)}")
    for index, repair in enumerate(repairs, len(destinations) + 1):
        title, *details = repair_lines(sim.world, sim.preview_road_repair(carrier, repair))
        ctx.out.print_line(f"{index}. {title}")
        for line in details:
            ctx.out.print_wrapped(line, indent=4)
    selected = _get_numeric_choice(tr("cargo.choose_destination"), len(destinations) + len(repairs), ctx=ctx)
    if selected is None:
        return None
    if selected < len(destinations):
        return destinations[selected], None
    order = repairs[selected - len(destinations)]
    return order.destination, order


def request_cargo_transport(sim: Any, ctx: UIContext) -> bool:
    for row in reversed(repair_history(sim.world)[-3:]):
        for line in repair_history_lines(sim.world, row):
            ctx.out.print_wrapped(line, indent=2)
        ctx.out.print_line()
    if sim.adventure_steps_per_year <= 0:
        ctx.out.print_dim(tr("cargo.paused"))
        ctx.inp.pause()
        return False
    options = _cargo_options(sim.world)
    if any(route.blocked and route.route_type in LAND_LINKS for route in sim.world.routes):
        ctx.out.print_line(tr("repair.hint", quantity=ROAD_SILVER))
    if not options:
        ctx.out.print_dim(tr("cargo.no_stock"))
        ctx.inp.pause()
        return False
    for index, (carrier, resource, kind, quantity) in enumerate(options, 1):
        label = tr("cargo.option", name=carrier.name, resource=tr(f"assets.kind_{resource}"), quantity=quantity,
                   source=tr(f"cargo.source_{kind}"))
        if resource == "moon_silver" and quantity >= ROAD_SILVER:
            if orders := available_repairs(sim.world, [carrier.location_id]):
                label += tr("repair.local_sites", place=sim.world.location_name(carrier.location_id),
                            roads=", ".join(sim.world.location_name(order.other_end) for order in orders))
        ctx.out.print_line(f"{index}. {label}")
    choice = _get_numeric_choice(tr("cargo.choose_load"), len(options), ctx=ctx)
    if choice is None:
        return False
    carrier, resource, _, available = options[choice]
    target = _choose_destination(sim, ctx, carrier, resource, available)
    if target is None:
        return False
    return _confirm_transport(sim, ctx, options[choice], *target)


def work_plan(forecast: RepairForecast, risk: WorkHazards) -> str:
    return tr("study.hazard_plan", normal=risk_percent(risk.uninterrupted),
              fast=tr("choice_press_on"), quick=risk_percent(risk.press_on),
              early=forecast.opening_day(CHOICE_PRESS_ON),
              safe=tr("choice_proceed_cautiously"), careful=risk_percent(risk.proceed_cautiously),
              late=forecast.opening_day(CHOICE_PROCEED_CAUTIOUSLY))


def risk_percent(value: float | None) -> str:
    return f"{value:.1f}%" if value is not None else "—"


def show_cautious_work(sim: Any, ctx: UIContext, offers: list[SurveyRepair], first: int) -> None:
    if not offers:
        return
    ctx.out.print_wrapped(tr("study.careful_hint"))
    for index, offer in enumerate(offers, first):
        plan = offer.cautious_work
        order = offer.forecast.order
        day = plan.transport.objective_day
        label = tr("study.careful_option", carrier=offer.carrier, place=sim.world.location_name(order.destination),
                   other=sim.world.location_name(order.other_end), source=tr(f"cargo.source_{offer.source_kind}"),
                   day=day, risk=risk_percent(plan.hazard_percent))
        ctx.out.print_wrapped(f"{index}. {label}")
        for party in offer.forecast.waiting:
            home = party.home_day(day)
            when = tr("repair.arrival", day=home) if home else tr("repair.missed")
            ctx.out.print_wrapped(tr("study.careful_home", name=party.name, when=when), indent=4)


def request_survey_repair(sim: Any, ctx: UIContext, offers: list[SurveyRepair]) -> bool:
    ctx.out.print_wrapped(tr("study.hazard_scope"))
    for index, offer in enumerate(offers, 1):
        title, *details = repair_lines(sim.world, offer.forecast, include_opening=False)
        ctx.out.print_wrapped(f"{index}. {title}")
        source = "study.local_repair_source" if offer.forecast.transport.on_site else "study.repair_source"
        ctx.out.print_wrapped(tr(source, reader=offer.reader, carrier=offer.carrier,
                                 source=tr(f"cargo.source_{offer.source_kind}"), day=offer.forecast.opening_day()),
                              indent=4)
        ctx.out.print_wrapped(work_plan(offer.forecast, offer.hazard_percent), indent=4)
        for line in details:
            ctx.out.print_wrapped(line, indent=4)
    show_cautious_work(sim, ctx, offers, len(offers) + 1)
    selected = _get_numeric_choice(tr("study.repair_pick"), 2 * len(offers), ctx=ctx, retry=True)
    if selected is None:
        return False
    cautious = selected >= len(offers)
    offer = offers[selected % len(offers)]
    order = offer.forecast.order
    load = (sim.world.get_character_by_id(offer.carrier_id), "moon_silver", offer.source_kind, ROAD_SILVER)
    return _confirm_transport(sim, ctx, load, order.destination, order, offer=offer, cautious_work=cautious)


def _confirm_transport(
    sim: Any, ctx: UIContext, load: tuple[Any, str, str, int], destination: str, order: RepairOrder | None,
    *, offer: SurveyRepair | None = None, cautious_work: bool = False,
) -> bool:
    carrier, resource, source_kind, available = load
    try:
        forecast = sim.preview_road_repair(carrier, order) if order else None
        estimate = forecast.transport if forecast else sim.estimate_cargo_transport(carrier.char_id, destination)
    except ValueError:
        ctx.out.print_warning(tr("cargo.no_route"))
        return False
    if order is None:
        ctx.out.print_line(tr("cargo.confirm", name=carrier.name, resource=tr(f"assets.kind_{resource}"),
                              destination=sim.world.location_name(destination)))
    else:
        ctx.out.print_line(tr("repair.confirm", name=carrier.name, quantity=ROAD_SILVER,
                              destination=sim.world.location_name(destination),
                              other=sim.world.location_name(order.other_end)))
        if forecast and not offer:
            ctx.out.print_line(tr("study.hazard_scope"))
            ctx.out.print_line(work_plan(forecast, repair_hazards(sim, carrier, source_kind, forecast)))
    if offer and cautious_work:
        estimate = offer.cautious_work.transport
        ctx.out.print_wrapped(tr("study.careful_confirm", day=estimate.objective_day,
                                 risk=risk_percent(offer.cautious_work.hazard_percent)))
    if estimate.on_site:
        ctx.out.print_line(tr("repair.local_estimate", place=sim.world.location_name(destination),
                              day=estimate.objective_day, done=estimate.completion_day, budget=estimate.budget))
    else:
        if order:
            ctx.out.print_line(tr("repair.return_plan"))
        ctx.out.print_line(" → ".join(map(sim.world.location_name, estimate.route)))
        ctx.out.print_line(tr("cargo.estimate", outbound=estimate.outbound, handling=estimate.handling,
                              returning=estimate.returning, budget=estimate.budget,
                              total=estimate.completion_day - 1, day=estimate.completion_day))
    if order is None:
        quantity_index = _get_numeric_choice(tr("cargo.quantity", maximum=available), available, ctx=ctx, retry=True)
        if quantity_index is None:
            return False
        quantity = quantity_index + 1
    else:
        consent = tr("repair.local_consent" if estimate.on_site else "repair.consent")
        if _get_numeric_choice(consent, 1, ctx=ctx, retry=True) is None:
            return False
        quantity = ROAD_SILVER
    try:
        if offer:
            run = start_survey_repair(sim, offer, cautious_work=cautious_work)
        else:
            run = sim.start_cargo_transport(carrier.char_id, destination, resource, quantity,
                                            source_kind=source_kind, repair=order)
    except ValueError:
        ctx.out.print_warning(tr("cargo.unavailable"))
        return False
    ctx.out.print_line(run.summary_log[-1])
    ctx.out.print_line(tr("watch.window", day=estimate.objective_day))
    ctx.inp.pause()
    return True
