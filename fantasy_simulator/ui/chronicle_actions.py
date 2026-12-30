"""The costly choices at the dig and the reading desk. Blank input never spends time."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, TypeVar

from ..app.archaeology import (
    Excavation, candidates_for_dig, candidates_for_study, excavate, excavation_options, preview, study,
)
from ..app.archive_visits import available_readers
from ..chronicles.archive import Archive, Key, citation
from ..chronicles.grammar import scribal_grammar
from ..i18n import get_locale, tr
from ..world_event.models import WorldEventRecord
from ..world_event.rendering import render_event_record
from .chronicle_presenter import reader_label, show_citations, show_original, show_testimony
from .screen_input import _get_numeric_choice

if TYPE_CHECKING:
    from ..chronicles.decipher import Reading
    from .screen_simulation import Simulator
    from .ui_context import UIContext

T = TypeVar("T")
PAGE_SIZE = 9


def _navigation(start: int, count: int, filterable: bool) -> list[str]:
    controls = []
    if start + PAGE_SIZE < count:
        controls.append("more")
    if start:
        controls.append("prev")
    if filterable:
        controls.append("filter")
    return controls


def choose(ctx: UIContext, title: str, entries: list[tuple[T, str]]) -> T | None:
    if not entries:
        ctx.out.print_dim(tr("chronicle.empty"))
        return None
    start = 0
    all_entries = entries
    while True:
        page = entries[start:start + PAGE_SIZE]
        stop = start + len(page)
        ctx.out.print_heading(title)
        if len(entries) > PAGE_SIZE:
            ctx.out.print_dim(tr("chronicle.page", start=start + 1, end=stop, count=len(entries)))
        navigation = _navigation(start, len(entries), len(all_entries) > PAGE_SIZE)
        labels = [label for _, label in page] + [tr("chronicle." + name) for name in navigation]
        for i, label in enumerate(labels, 1):
            ctx.out.print_line(f"  {i}. {label}")
        pick = _get_numeric_choice(tr("chronicle.select"), len(labels), ctx, retry=True)
        if pick is None:
            return None
        if pick < len(page):
            return page[pick][0]
        control = navigation[pick - len(page)]
        if control == "filter":
            # Search only what the viewer could read by turning the pages.
            query = ctx.inp.read_line(tr("chronicle.query")).strip().casefold()
            matches = [row for row in all_entries if query in row[1].casefold()]
            if matches:
                entries, start = matches, 0
            else:
                ctx.out.print_dim(tr("chronicle.empty"))
        else:
            start += PAGE_SIZE if control == "more" else -PAGE_SIZE


def travel_label(plan: Excavation) -> str:
    if plan.travel is None:
        return tr("chronicle.local")
    return tr("chronicle.travel", days=plan.travel.completion_day)


def _layers(sim: Simulator, ctx: UIContext, plans: list[Excavation]) -> Excavation | None:
    sites: dict[str, list[Excavation]] = defaultdict(list)
    for plan in plans:
        sites[plan.key.site_id].append(plan)
    world = sim.world
    entries = [(site, tr("chronicle.chamber", site=world.location_name(site), year=group[0].year,
                         count=len(group), travel=travel_label(group[0]))) for site, group in sites.items()]
    chosen = choose(ctx, tr("chronicle.choose_site"), entries)
    if not chosen:
        return None
    rows = []
    for plan in sites[chosen]:
        layer = tr("chronicle.trench", site=world.location_name(chosen), year=plan.year, depth=world.year - plan.year)
        rows.append((plan, tr("chronicle.layer", layer=layer, number=plan.number)))
    return choose(ctx, world.location_name(chosen), rows)


def _choose_plan(sim: Simulator, ctx: UIContext, key: Key | None) -> Excavation | None:
    world = sim.world
    if key is None:
        readers_here = [(actor.char_id, reader_label(world, actor, site)) for actor, site in available_readers(sim)]
        if not readers_here:
            ctx.out.print_warning(tr("chronicle.no_readers"))
            return None
        reader = choose(ctx, tr("chronicle.people"), readers_here)
        return _layers(sim, ctx, excavation_options(sim, reader)) if reader else None
    offers = [(plan, reader_label(world, actor, plan.origin) + "  ·  " + travel_label(plan))
              for actor, plan in candidates_for_dig(sim, key)]
    if not offers:
        ctx.out.print_warning(tr("chronicle.no_route" if any(available_readers(sim)) else "chronicle.no_readers"))
        return None
    offers.sort(key=lambda pair: pair[0].travel.completion_day if pair[0].travel else 0)
    return choose(ctx, tr("chronicle.people"), offers)


def request_dig(sim: Simulator, ctx: UIContext, key: Key | None = None) -> tuple[bool, Key | None, str | None]:
    plan = _choose_plan(sim, ctx, key)
    if not plan:
        return False, None, None
    world = sim.world
    actor = world.get_character_by_id(plan.reader_id)
    if not actor:
        raise ValueError("Missing expedition leader")
    site = world.location_name(plan.key.site_id)
    title = tr("chronicle.trench", site=site, year=plan.year, depth=world.year - plan.year)
    if plan.travel:
        ctx.out.print_line(tr("chronicle.route", route=" → ".join(map(world.location_name, plan.travel.route))))
        ctx.out.print_warning(tr("chronicle.risk"))
    action = tr("chronicle.go" if plan.travel else "chronicle.go_local", name=actor.name)
    title = tr("chronicle.layer", layer=title, number=plan.number)
    if not choose(ctx, title, [(True, action)]):
        return False, None, None
    result = excavate(sim, plan)
    if isinstance(result, WorldEventRecord):
        ctx.out.print_success(render_event_record(result, world=world))
        return True, citation(result), actor.char_id
    ctx.out.print_line(tr("chronicle.mission", name=actor.name, site=site))
    return True, None, None


def _guess(ctx: UIContext, reading: Reading) -> str | None:
    ctx.out.print_dim(tr("chronicle.order", order=reading.order))
    if {"at", "toward", "from"}.intersection(reading.forms):
        ctx.out.print_dim(tr("chronicle." + reading.adposition))
    title = tr("chronicle.direction" if reading.asks_destination else "chronicle.roles")
    return choose(ctx, title, [(name, name) for name in reading.choices])


def _reader(sim: Simulator, ctx: UIContext, key: Key) -> str | None:
    entries = []
    for actor, site, reading in candidates_for_study(sim, key):
        label = tr("chronicle.readable", person=reader_label(sim.world, actor, site), count=len(reading.known),
                   total=len(reading.forms), method=tr("chronicle.method." + reading.method))
        if reading.clues and any(c.transfers for c in reading.clues.values()):
            label = tr("chronicle.has_loan", reader=label)
        if reading.testimony:
            label = tr("chronicle.witness", reader=label)
        entries.append((actor.char_id, label))
    if not entries:
        ctx.out.print_warning(tr("chronicle.no_readers"))
        return None
    return choose(ctx, tr("chronicle.people"), entries)


def _study_turn(sim: Simulator, ctx: UIContext, key: Key, actor_id: str) -> bool:
    world = sim.world
    archive = Archive.current(world)
    reading = preview(sim, key, actor_id)
    parts = "  ·  ".join("-".join(token.segments) for token in reading.text.tokens)
    ctx.out.print_dim(tr("chronicle.parts", parts=parts))
    ctx.out.print_line(tr("chronicle.gloss", gloss=reading.gloss(get_locale())))
    if reading.testimony:
        actor = world.get_character_by_id(actor_id)
        if actor:
            show_testimony(world, ctx, reading.testimony, actor.name, world.year - archive.originals[key].event.year,
                           reading.forms)
    if reading.unknown:
        ctx.out.print_dim(tr("chronicle.unknown_word"))
    show_citations(world, archive, reading, ctx)
    guess = None
    if reading.choices:
        guess = _guess(ctx, reading)
        if not guess:
            return False
    else:
        label = tr("chronicle.study", method=tr("chronicle.method." + reading.method))
        if not choose(ctx, reading.text.surface, [(True, label)]):
            return False
    note = study(sim, key, actor_id, guess)
    if note.render_params["chronicle"]["method"] == "reject":
        ctx.out.print_warning(tr("chronicle.refuted", name=guess))
    else:
        ctx.out.print_success(render_event_record(note, world=world))
    language = archive.originals[key].tablet.language_key
    roots = scribal_grammar(world).lexicon.roots
    words = []
    for root, old in note.render_params["chronicle"]["words"].items():
        if (language, root, old) not in archive.words:
            gloss = (roots[root].gloss_ja if get_locale() == "ja" else "") or roots[root].gloss_en
            words.append(f"{old} → {gloss}")
    if words:
        ctx.out.print_line(tr("chronicle.learnt", words="  ·  ".join(words)))
    return True


def read_rubbing(sim: Simulator, ctx: UIContext, key: Key, actor_id: str | None = None) -> bool:
    show_original(sim.world, Archive.current(sim.world), key, ctx)
    if sim.get_pending_adventure_choices():
        ctx.out.print_warning(tr("auto_pause_pending_decision"))
        return False
    free = {actor.char_id for actor, _ in available_readers(sim)}
    if actor_id not in free:
        actor_id = _reader(sim, ctx, key)
    changed = False
    while actor_id and key not in Archive.current(sim.world).published:
        if not _study_turn(sim, ctx, key, actor_id):
            break
        changed = True
        if sim.get_pending_adventure_choices() or actor_id not in {a.char_id for a, _ in available_readers(sim)}:
            break
    return changed
