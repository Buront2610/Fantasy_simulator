"""Follow one public event forward. The observer does not influence who finds it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..app.watch import tracked_journeys
from ..chronicles.archive import BURIAL_YEARS, Archive, Key
from ..chronicles.grammar import read_text, scribal_grammar
from ..chronicles.threads import transmission
from ..i18n import get_locale, tr
from ..world_event.rendering import render_event_record
from .chronicle_actions import choose
from .chronicle_presenter import culture, heading, status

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


def read_lineage(sim: Simulator, ctx: UIContext, archive: Archive) -> Key | None:
    """Read a sequence of recovered originals, not a retrospective omniscient narration."""
    world = sim.world
    grammar = scribal_grammar(world)

    def translation(key: Key) -> str:
        original = archive.originals[key]
        return read_text(grammar, original.tablet, original.event.year).translation(get_locale())

    rows = []
    for chain in transmission(archive):
        years = [archive.originals[chain[0]].event.year, *(archive.published[k].year for k in chain)]
        rows.append((chain, tr("chronicle.span", dates=" → ".join(map(str, years)), text=translation(chain[0]))))
    chosen = choose(ctx, tr("chronicle.lineage"), rows)
    if not chosen:
        return None
    entries = []
    for key in chosen:
        find, reading = archive.finds[key], archive.published[key]
        title = heading(world, archive, key)
        entries.append((key, title))
        ctx.out.print_heading(title)
        ctx.out.print_line(tr("chronicle.inscribed", surface=archive.originals[key].tablet.surface))
        ctx.out.print_success(tr("chronicle.translated", text=translation(key)))
        ctx.out.print_line(tr("chronicle.recovered", year=find.year, name=find.render_params["name"],
                              culture=culture(world, find.render_params["chronicle"]["culture"])))
        ctx.out.print_line(tr("chronicle.interpreted", year=reading.year, name=reading.render_params["name"],
                              culture=culture(world, reading.render_params["chronicle"]["culture"])))
    return choose(ctx, tr("chronicle.inspect"), entries)


def follow_into_future(
    sim: Simulator, ctx: UIContext, archive: Archive, key: Key | None = None, *, announce: bool = True,
    linked: bool = False,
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
    if announce and not linked:
        ctx.out.print_heading(render_event_record(event, world=world))
    if event.year == world.year and not linked:
        show_scribes(sim, ctx, archive, event)
    ctx.out.print_warning(tr("chronicle.future_risk", years=target - world.year))
    if not choose(ctx, tr("chronicle.future_prompt"), [(True, tr("chronicle.advance", year=target))]):
        return False, None
    advance_to_year(sim, ctx, target)
    later = Archive.current(world)
    # Following a find is a lead to a specific deposit. Other towns may have used different words.
    copies = [key] if linked and key else [Key(event.record_id, t.site_id) for t in event.tablets]
    ctx.out.print_heading(tr("chronicle.arrival", year=event.year, now=world.year))
    rows = [(k, tr("chronicle.entry", site=world.location_name(k.site_id), status=status(world, later, k)))
            for k in copies]
    return True, choose(ctx, tr("chronicle.locate"), rows)
