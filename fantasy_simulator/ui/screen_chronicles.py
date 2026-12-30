"""Excavate ancient records and follow their witnesses through a living world."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from ..app.manuscripts import copy_trips
from ..app.recitation import recitations
from ..app.teaching import teaching_options
from ..app.watch import advance_until_watch
from ..chronicles.accounts import is_publication
from ..chronicles.archive import BURIAL_YEARS, Archive, Key
from ..chronicles.grammar import read_text, scribal_grammar
from ..chronicles.threads import references
from ..i18n import get_locale, tr
from ..world_event.rendering import render_event_record
from ..world_language.regional import DIALECT
from .chronicle_actions import PAGE_SIZE, choose, read_rubbing, request_dig
from .chronicle_copyists import choose_trip
from .chronicle_eras import follow_into_future, read_lineage, show_scribes
from .chronicle_inquiries import choose_dialect, choose_inquiry, has_inquiries
from .chronicle_presenter import heading, reference_titles, show_page, status, thread_title
from .chronicle_teaching import choose_lesson, choose_recital
from .chronicle_words import entries, show_history
from .screen_adventures import _resolve_pending_adventure_choice

if TYPE_CHECKING:
    from ..chronicles.threads import Thread
    from .screen_simulation import Simulator
    from .ui_context import UIContext


def has_chronicles(sim: Simulator) -> bool:
    return any(record.tablets for record in sim.world.event_records)


def _follow(sim: Simulator, ctx: UIContext, archive: Archive, key: Key) -> tuple[bool, Key | None]:
    world = sim.world
    links = show_page(world, archive, key, ctx)
    plans = teaching_options(sim, archive, source=key)
    actions: list[tuple[Thread | Literal["teach", "references", "fetch", "recite"], str]] = [
        (item, thread_title(world, item)) for item in links
    ]
    readers = recitations(sim, archive, key)
    if readers:
        actions.insert(0, ("recite", tr("chronicle.recite_page", dialect=readers[0].recital.dialect)))
    if plans:
        actions.append(("teach", tr("chronicle.teach_page")))
    if copy_trips(sim, key, archive):
        actions.append(("fetch", tr("chronicle.fetch_page")))
    evidence = references(archive, key)
    title = tr("chronicle.references", count=len(evidence))
    if evidence:
        actions.insert(PAGE_SIZE - 1, ("references", title))
    if not actions:
        return False, None
    pick = choose(ctx, tr("chronicle.see"), actions)
    if pick is None:
        return False, None
    if pick == "recite":
        return choose_recital(sim, ctx, archive, readers), key
    if pick == "teach":
        # Reopen the same page with its new link to the teacher's account.
        return choose_lesson(sim, ctx, archive, plans=plans), key
    if pick == "references":
        return False, choose(ctx, title, reference_titles(world, archive, key, evidence))
    if pick == "fetch":
        return choose_trip(sim, ctx, archive, key), None
    thread = pick
    rows = [(k, tr("chronicle.entry", site=world.location_name(k.site_id), status=status(world, archive, k)))
            for k in thread.copies]
    return False, choose(ctx, thread_title(world, thread), rows)


def _browse(sim: Simulator, ctx: UIContext, key: Key | None, reader: str | None = None) -> bool:
    changed = False
    while key is not None:
        archive = Archive.current(sim.world)
        if key not in archive.finds:
            if sim.get_pending_adventure_choices():
                ctx.out.print_warning(tr("auto_pause_pending_decision"))
                break
            if key in archive.reserved:
                ctx.out.print_dim(status(sim.world, archive, key))
                break
            if not archive.originals[key].buried_long_enough(sim.world.year):
                ctx.out.print_dim(status(sim.world, archive, key))
                advanced, key = follow_into_future(sim, ctx, archive, key, linked=True)
                changed |= advanced
                continue
            updated, key, reader = request_dig(sim, ctx, key)
            changed |= updated
            continue
        if key not in archive.published:
            changed |= read_rubbing(sim, ctx, key, reader)
            archive = Archive.current(sim.world)
            if key not in archive.published:
                break
        updated, key = _follow(sim, ctx, archive, key)
        changed |= updated
        reader = None
    return changed


def _index(sim: Simulator, ctx: UIContext, archive: Archive, section: str) -> Key | None:
    if section == "words":
        words = [(entry, entry.title) for entry in entries(sim.world, archive)]
        selected = choose(ctx, tr("chronicle.words"), words)
        if selected:
            show_history(sim.world, archive, selected, ctx)
            return selected.key
        return None
    keys = list(archive.published if section == "read" else archive.unread())
    grammar = scribal_grammar(sim.world)
    rows = []
    for key in reversed(keys):
        title = heading(sim.world, archive, key)
        item = archive.originals[key]
        if section == "read":
            text = read_text(grammar, item.tablet, item.event.year).translation(get_locale())
        else:
            text = item.tablet.surface
        rows.append((key, f"{title}  ·  {text}"))
    return choose(ctx, tr("chronicle." + section), rows)


def _new_tablets(sim: Simulator, ctx: UIContext, archive: Archive) -> None:
    """Observe the act of writing this year. It never creates a find or a translation."""
    world = sim.world
    rows = [(event, render_event_record(event, world=world)) for event in reversed(world.event_records)
            if event.tablets and event.year == world.year]
    event = choose(ctx, tr("chronicle.fresh"), rows)
    if event:
        ctx.out.print_heading(render_event_record(event, world=world))
        show_scribes(sim, ctx, archive, event)


def _watch(sim: Simulator, ctx: UIContext) -> bool:
    if sim.get_pending_adventure_choices():
        return _resolve_pending_adventure_choice(sim, ctx=ctx)
    advance = advance_until_watch(sim, 90)
    ctx.out.print_line(tr("chronicle.watch_days", days=advance["days_advanced"]))
    for event_id in advance["event_ids"]:
        event = sim.world.get_event_by_id(event_id)
        if event and event.visibility == "public":
            ctx.out.print_line(render_event_record(event, world=sim.world))
    return bool(advance["days_advanced"])


def _show_summary(sim: Simulator, ctx: UIContext, archive: Archive) -> None:
    world, out = sim.world, ctx.out
    buried = sum(1 for _ in archive.buried(world.year))
    out.print_separator()
    out.print_heading(tr("chronicle.title", year=world.year))
    out.print_line(tr("chronicle.counts", buried=buried, open=len(archive.finds) - len(archive.published),
                      read=len(archive.published), words=len(archive.words) + len(archive.quotations)))
    if not buried and not archive.finds and archive.originals:
        first = min(item.event.year for item in archive.originals.values()) + BURIAL_YEARS
        if first > world.year:
            out.print_dim(tr("chronicle.wait", age=BURIAL_YEARS, year=first))
    regional = archive.usage and archive.usage.definition.regional_annals
    out.print_dim(tr("chronicle.local_rule" if regional else "chronicle.rule"))


def _show_missions(sim: Simulator, ctx: UIContext) -> bool:
    world, out = sim.world, ctx.out
    missions = [run for run in world.active_adventures if run.objective
                and (run.objective.excavation_id or run.objective.study_volume)]
    for run in missions:
        travel = "chronicle.transit"
        if run.objective and run.objective.study_volume:
            travel = "chronicle.carrying" if run.objective.status == "completed" else "chronicle.copy_transit"
        out.print_dim(tr(travel, name=run.character_name, site=world.location_name(run.destination),
                         home=world.location_name(run.origin)))
    return bool(missions)


def _menu(sim: Simulator, ctx: UIContext, archive: Archive) -> str | None:
    _show_summary(sim, ctx, archive)
    world = sim.world
    choices = ["dig", "open", "read", "words"]
    missions = _show_missions(sim, ctx)
    if sim.get_pending_adventure_choices():
        choices.append("decision")
    elif missions:
        choices.append("watch")
    if any(item.event.year == world.year for item in archive.originals.values()):
        choices.append("fresh")
    if any(not item.buried_long_enough(world.year) for item in archive.originals.values()):
        choices.append("future")
    if any(is_publication(archive.originals[key].event) for key in archive.published):
        choices.append("lineage")
    if has_inquiries(archive, world.year):
        choices.append("inquiries")
    if archive.published and not sim.get_pending_adventure_choices():
        choices.append("teach")
        if world._setting_bundle.world_definition.regional_annals and sim.adventure_steps_per_year > 0:
            choices.append("fetch")
    if any(change.cause_key == DIALECT for change in world.language_evolution_history):
        choices.append("dialects")
    return choose(ctx, tr("chronicle.menu"), [(name, tr("chronicle." + name)) for name in choices])


def show_chronicles(sim: Simulator, ctx: UIContext) -> bool:
    changed = False
    while True:
        archive = Archive.current(sim.world)
        section = _menu(sim, ctx, archive)
        if section is None:
            return changed
        if section in {"watch", "decision"}:
            changed |= _watch(sim, ctx)
        elif section == "teach":
            changed |= choose_lesson(sim, ctx, archive)
        elif section == "fetch":
            if key := _index(sim, ctx, archive, "read"):
                changed |= choose_trip(sim, ctx, archive, key)
        elif section == "fresh":
            _new_tablets(sim, ctx, archive)
        elif section == "inquiries":
            changed |= _browse(sim, ctx, choose_inquiry(sim, ctx, archive))
        elif section == "dialects":
            changed |= _browse(sim, ctx, choose_dialect(sim, ctx, archive))
        elif section == "lineage":
            changed |= _browse(sim, ctx, read_lineage(sim, ctx, archive))
        elif section == "future":
            advanced, key = follow_into_future(sim, ctx, archive)
            changed |= advanced
            changed |= _browse(sim, ctx, key)
        elif section == "dig":
            if sim.get_pending_adventure_choices():
                ctx.out.print_warning(tr("auto_pause_pending_decision"))
                continue
            updated, key, reader = request_dig(sim, ctx)
            changed |= updated
            changed |= _browse(sim, ctx, key, reader)
        else:
            changed |= _browse(sim, ctx, _index(sim, ctx, archive, section))
