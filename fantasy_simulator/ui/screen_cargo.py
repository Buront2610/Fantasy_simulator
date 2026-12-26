"""Request physical transport of resources owned by the selected carrier."""

from typing import Any

from ..adventure.cargo_model import CARGO_CAPACITY
from ..adventure.roadwork import LAND_LINKS, available_repairs
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..character_model.life_stages import can_depart
from ..i18n import tr
from .screen_input import _get_numeric_choice
from .ui_context import UIContext


def _cargo_options(world: Any) -> list[tuple[Any, str, str, int]]:
    options = []
    for (resource, owner, holder), quantity in sorted(world.assets.stocks.items()):
        if owner.kind != "character":
            continue
        carrier = world.get_character_by_id(owner.reference_id)
        if carrier is None or not carrier.alive or carrier.injury_status != "none" or carrier.active_adventure_id:
            continue
        if not can_depart(carrier, world, leader=True, purpose="transport"):
            continue
        if holder not in (owner, AssetRef("site", carrier.location_id)):
            continue
        options.append((carrier, resource, holder.kind, min(quantity, CARGO_CAPACITY)))
    return options


def _choose_destination(sim: Any, ctx: UIContext, carrier: Any,
                        can_repair: bool) -> tuple[str, RepairOrder | None] | None:
    destinations = sorted(site for site in sim.world.reachable_location_ids(carrier.location_id)
                          if site != carrier.location_id)
    if not destinations:
        ctx.out.print_warning(tr("cargo.no_route"))
        return None
    for index, site in enumerate(destinations, 1):
        ctx.out.print_line(f"{index}. {sim.world.location_name(site)}")
    repairs = available_repairs(sim.world, destinations) if can_repair else []
    for index, repair in enumerate(repairs, len(destinations) + 1):
        label = tr("repair.option", destination=sim.world.location_name(repair.destination),
                   other=sim.world.location_name(repair.other_end), quantity=ROAD_SILVER,
                   effect=sim.preview_road_repair(carrier, repair))
        ctx.out.print_line(f"{index}. {label}")
    selected = _get_numeric_choice(tr("cargo.choose_destination"), len(destinations) + len(repairs), ctx=ctx)
    if selected is None:
        return None
    if selected < len(destinations):
        return destinations[selected], None
    order = repairs[selected - len(destinations)]
    return order.destination, order


def request_cargo_transport(sim: Any, ctx: UIContext) -> bool:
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
        ctx.out.print_line(f"{index}. {label}")
    choice = _get_numeric_choice(tr("cargo.choose_load"), len(options), ctx=ctx)
    if choice is None:
        return False
    carrier, resource, source_kind, available = options[choice]
    target = _choose_destination(sim, ctx, carrier, resource == "moon_silver" and available >= ROAD_SILVER)
    if target is None:
        return False
    destination, order = target
    try:
        estimate = sim.estimate_cargo_transport(carrier.char_id, destination)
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
    ctx.out.print_line(" → ".join(map(sim.world.location_name, estimate.route)))
    ctx.out.print_line(tr("cargo.estimate", outbound=estimate.outbound, handling=estimate.handling,
                          returning=estimate.returning, budget=estimate.budget,
                          total=estimate.outbound + estimate.handling + estimate.returning))
    if order is None:
        quantity_index = _get_numeric_choice(tr("cargo.quantity", maximum=available), available, ctx=ctx, retry=True)
        if quantity_index is None:
            return False
        quantity = quantity_index + 1
    else:
        if _get_numeric_choice(tr("repair.consent"), 1, ctx=ctx, retry=True) is None:
            return False
        quantity = ROAD_SILVER
    try:
        run = sim.start_cargo_transport(carrier.char_id, destination, resource, quantity,
                                        source_kind=source_kind, repair=order)
    except ValueError:
        ctx.out.print_warning(tr("cargo.unavailable"))
        return False
    ctx.out.print_line(run.summary_log[-1])
    ctx.inp.pause()
    return True
