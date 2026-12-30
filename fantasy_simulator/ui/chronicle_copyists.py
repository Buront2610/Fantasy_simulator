"""Show where an edition is and which of the local rubbings it could help read."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..app.manuscripts import CopyTrip, copy_trips, fetch_translation, prospects
from ..chronicles.archive import Archive, Key
from ..i18n import tr
from .chronicle_actions import choose
from .chronicle_presenter import heading

if TYPE_CHECKING:
    from .screen_simulation import Simulator
    from .ui_context import UIContext


def _label(sim: Simulator, plan: CopyTrip) -> str:
    world = sim.world
    copyist = world.get_character_by_id(plan.reader)
    if not copyist:
        raise ValueError("Missing copyist")
    return tr("chronicle.trip_label", name=copyist.name, home=world.location_name(plan.home),
              site=world.location_name(plan.library), days=plan.travel.completion_day)


def choose_trip(sim: Simulator, ctx: UIContext, archive: Archive, key: Key) -> bool:
    world, out = sim.world, ctx.out
    offers = [(plan, _label(sim, plan)) for plan in copy_trips(sim, key, archive)]
    if not offers:
        out.print_dim(tr("chronicle.no_trip"))
        return False
    plan = choose(ctx, tr("chronicle.copyists"), offers)
    if not plan:
        return False
    out.print_heading(heading(world, archive, key))
    out.print_line(tr("chronicle.route", route=" → ".join(map(world.location_name, plan.travel.route))))
    out.print_dim(tr("chronicle.trip_time", outbound=plan.travel.outbound, work=plan.travel.handling,
                     returning=plan.travel.returning, total=plan.travel.completion_day))
    leads = prospects(sim, archive, plan)
    if leads:
        out.print_line(tr("chronicle.prospects", site=world.location_name(plan.home)))
        for lead in leads[:5]:
            actor = world.get_character_by_id(lead.reader)
            if actor:
                title = heading(world, archive, lead.text)
                method = tr("chronicle.method." + lead.method)
                out.print_dim(tr("chronicle.prospect", title=title, reader=actor.name, method=method,
                                 gain=tr("chronicle.gain", count=lead.words) if lead.words else ""))
    else:
        out.print_dim(tr("chronicle.no_prospect"))
    out.print_warning(tr("chronicle.trip_risk"))
    if not choose(ctx, _label(sim, plan), [(True, tr("chronicle.trip_confirm"))]):
        return False
    run = fetch_translation(sim, plan)
    out.print_success(run.summary_log[0])
    return True
