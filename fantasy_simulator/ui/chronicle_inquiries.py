"""Start a comparison with a public date and a question, without disclosing a buried text."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterator

from ..app.archive_visits import available_readers
from ..app.recitation import recitations
from ..chronicles.archive import Archive, Key
from ..i18n import tr
from ..world_language.practice import SPEAKER
from ..world_language.regional import DIALECT
from .chronicle_actions import choose
from .chronicle_dialects import show_dialect
from .chronicle_presenter import status

if TYPE_CHECKING:
    from ..world_event.models import WorldEventRecord
    from .screen_simulation import Simulator
    from .ui_context import UIContext


_TOPICS = {
    "adventure_rescued": "rescue",
    "dying_rescued": "rescue",
    "adventure_medicine_given": "remedy",
    "adventure_medicine_missed": "remedy",
    "war_battle": "battle",
    "war_declared": "war",
    "location_faction_changed": "transfer",
    "marriage": "couple",
    "route_blocked": "road",
    "route_reopened": "road",
    "adventure_road_repaired": "road",
}


def _topic(event: WorldEventRecord) -> str | None:
    # Two markets can disagree about a single word even when they share the same language.
    if "consignment" in event.render_params and len(event.tablets) == 2:
        return "market"
    if (event.kind in _TOPICS and len({t.language_key for t in event.tablets}) > 1
            and len({t.culture_key for t in event.tablets}) > 1):
        return _TOPICS[event.kind]
    return None


def _leads(archive: Archive, year: int) -> Iterator[tuple[str, list[Key]]]:
    arrivals: dict[str, Key] = {}
    for original in archive.originals.values():
        event = original.event
        if not original.buried_long_enough(year) or not event.location_id:
            continue
        if event.kind == "migrant_speech":
            # This is a dated link between two independent speakers, even if no loan resulted.
            previous = arrivals.get(event.render_params["arrival_speech"]["earlier"])
            if previous:
                yield "arrivals", [previous, original.key]
            arrivals[event.record_id] = original.key
        elif event.tablets[0].site_id == original.tablet.site_id and (topic := _topic(event)):
            yield topic, [Key(event.record_id, t.site_id) for t in event.tablets]


def has_inquiries(archive: Archive, year: int) -> bool:
    return next(_leads(archive, year), None) is not None


def choose_inquiry(sim: Simulator, ctx: UIContext, archive: Archive) -> Key | None:
    world = sim.world
    local = {site for _, site in available_readers(sim)} if not sim.get_pending_adventure_choices() else set()

    def on_site(key: Key) -> bool:
        return key.site_id in local and key not in archive.finds and key not in archive.reserved

    def rank(key: Key) -> tuple[int, str]:
        # Storage order can give away the victor, aggressor or rescuer.
        priority = 0 if on_site(key) else 1 if key in archive.finds else 2
        return priority, key.site_id

    leads = []
    for topic, pair in _leads(archive, world.year):
        earlier = archive.originals[pair[0]].event
        event = archive.originals[pair[-1]].event
        keys = sorted(pair, key=rank)
        read = sum(k in archive.published for k in keys)
        here = on_site(keys[0])
        question = (tr("chronicle.ask.arrivals", first=earlier.year) if topic == "arrivals"
                    else tr("chronicle.ask." + topic))
        label = tr("chronicle.inquiry", year=event.year, site=world.location_name(event.location_id or ""),
                   question=question, read=read, total=len(keys))
        if here:
            label = tr("chronicle.nearby", text=label)
        leads.append(((not here, read == len(keys), event.year, event.month, event.day), topic, keys, label))

    # Show a range of subjects before the long runs of battles or road closures.
    seen: set[str] = set()
    first: list[tuple[list[Key], str]] = []
    rest: list[tuple[list[Key], str]] = []
    for _, topic, keys, label in sorted(leads, key=lambda row: row[0]):
        (rest if topic in seen else first).append((keys, label))
        seen.add(topic)
    selected = choose(ctx, tr("chronicle.lead_list"), first + rest)
    if not selected:
        return None
    rows = []
    separate_dates = selected[0].source_id != selected[-1].source_id
    for key in selected:
        label = tr("chronicle.entry", site=world.location_name(key.site_id), status=status(world, archive, key))
        if separate_dates:
            label = tr("chronicle.thread", year=archive.originals[key].event.year, text=label)
        rows.append((key, tr("chronicle.nearby", text=label) if on_site(key) else label))
    return choose(ctx, tr("chronicle.locate"), rows)


def _show_readers(sim: Simulator, ctx: UIContext, dialect: str) -> None:
    if sim.get_pending_adventure_choices():
        return
    readers = sorted((-actor.known_languages[dialect], actor.name, sim.world.location_name(site))
                     for actor, site in available_readers(sim) if actor.known_languages.get(dialect, 0) >= SPEAKER)
    if readers:
        ctx.out.print_highlighted(tr("chronicle.dialect_readers"))
        for score, name, site in readers:
            ctx.out.print_line(tr("chronicle.dialect_reader", name=name, site=site, score=-score))
    else:
        ctx.out.print_dim(tr("chronicle.no_dialect_reader"))


def choose_dialect(sim: Simulator, ctx: UIContext, archive: Archive) -> Key | None:
    """Trace a public split to its two earlier witnesses and the numbered deposits left by its speakers."""
    world = sim.world
    branches = []
    for change in world.language_evolution_history:
        if change.cause_key != DIALECT:
            continue
        texts = [k for k, item in archive.originals.items() if item.tablet.language_key == change.language_key]
        label = tr("chronicle.dialect_branch", year=change.year, dialect=change.payload["display_name"],
                   total=len(texts), read=sum(k in archive.published for k in texts))
        branches.append(((change, texts), label))
    selection = choose(ctx, tr("chronicle.dialects"), branches)
    if not selection:
        return None
    branch, texts = selection
    show_dialect(world, branch.language_key, ctx)
    _show_readers(sim, ctx, branch.language_key)
    origin = world.get_event_by_id(branch.cause_event_id)
    if not origin:
        raise ValueError("Missing dialect origin")
    prior = origin.render_params["arrival_speech"]["earlier"]
    sources = {prior: "early", origin.record_id: "founding"}
    numbers = archive.trench_numbers()
    rows = []
    # Surface recovered texts before the long list of buried strata. Keep chronological order in each group.
    texts.sort(key=lambda key: key not in archive.finds)
    for key in [k for k in archive.originals if k.source_id in sources] + texts:
        label = tr("chronicle.dialect_deposit", year=archive.originals[key].event.year,
                   site=world.location_name(key.site_id), number=numbers[key],
                   role=tr("chronicle.phase_" + sources.get(key.source_id, "later")),
                   status=status(world, archive, key))
        if key in archive.published and (readers := recitations(sim, archive, key)):
            label = tr("chronicle.can_recite", entry=label, count=len(readers))
        rows.append((key, label))
    return choose(ctx, tr("chronicle.locate"), rows)
