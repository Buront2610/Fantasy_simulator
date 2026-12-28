"""Follow one public event forward. The observer does not influence who finds it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..app.watch import tracked_journeys
from ..chronicles.archive import BURIAL_YEARS, Archive, Key
from ..i18n import tr
from ..world_event.rendering import render_event_record
from .chronicle_actions import choose
from .chronicle_presenter import heading, status

if TYPE_CHECKING:
    from ..world_event.models import WorldEventRecord
    from .screen_simulation import Simulator
    from .ui_context import UIContext

FOLLOW_YEARS = 300


def advance_to_year(sim: Simulator, ctx: UIContext, year: int) -> None:
    while sim.world.year < year:
        sim.advance_years(min(50, year - sim.world.year))
        ctx.out.print_dim(tr("chronicle.progress", year=sim.world.year))


def show_scribes(sim: Simulator, ctx: UIContext, archive: Archive, event: WorldEventRecord) -> None:
    for tablet in event.tablets:
        ctx.out.print_dim(heading(sim.world, archive, Key(event.record_id, tablet.site_id)))
        ctx.out.print_line(tr("chronicle.inscribed", surface=tablet.surface))
    ctx.out.print_dim(tr("chronicle.wet", year=event.year + BURIAL_YEARS))


def _recent_event(sim: Simulator, ctx: UIContext) -> WorldEventRecord | None:
    world = sim.world
    rows = [
        (event, tr("chronicle.thread", year=event.year, text=render_event_record(event, world=world)))
        for event in reversed(world.event_records)
        if event.tablets and world.year - event.year < BURIAL_YEARS
    ]
    return choose(ctx, tr("chronicle.future"), rows)


def follow_into_future(
    sim: Simulator, ctx: UIContext, archive: Archive, key: Key | None = None,
) -> tuple[bool, Key | None]:
    """Return a site to investigate, including the case where other people already found it."""
    if sim.get_pending_adventure_choices() or tracked_journeys(sim):
        ctx.out.print_warning(tr("chronicle.finish_trip"))
        return False, None
    event = archive.originals[key].event if key else _recent_event(sim, ctx)
    world = sim.world
    if not event or world.year - event.year >= BURIAL_YEARS:
        return False, None
    target = event.year + FOLLOW_YEARS
    ctx.out.print_heading(render_event_record(event, world=world))
    if event.year == world.year:
        show_scribes(sim, ctx, archive, event)
    ctx.out.print_warning(tr("chronicle.future_risk", years=target - world.year))
    if not choose(ctx, tr("chronicle.future_prompt"), [(True, tr("chronicle.advance", year=target))]):
        return False, None
    advance_to_year(sim, ctx, target)
    later = Archive.current(world)
    copies = [Key(event.record_id, t.site_id) for t in event.tablets]
    ctx.out.print_heading(tr("chronicle.arrival", year=event.year, now=world.year))
    rows = [(k, tr("chronicle.entry", site=world.location_name(k.site_id), status=status(world, later, k)))
            for k in copies]
    return True, choose(ctx, tr("chronicle.locate"), rows)
