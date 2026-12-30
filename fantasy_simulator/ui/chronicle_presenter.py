"""An archive page only shows translations that have been published in this world."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..chronicles.accounts import is_publication
from ..chronicles.archive import BURIAL_YEARS, Archive, Key, citation
from ..chronicles.grammar import read_text, scribal_grammar
from ..chronicles.threads import Reference, Thread, follow, milestones
from ..i18n import get_locale, tr
from ..world_event.rendering import render_event_record
from .chronicle_dialects import show_dialect
from .chronicle_usage import show_local_usage
from .chronicle_words import entries, language, loan_route, show_comparisons
from .distress import show_message

if TYPE_CHECKING:
    from ..character import Character
    from ..chronicles.archive import Original
    from ..chronicles.decipher import Reading
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from .ui_context import UIContext


def culture(world: World, key: str | None) -> str:
    entries = world._setting_bundle.world_definition.culture_entries()
    return next((e.display_name for e in entries if e.key == key), tr("chronicle.unknown"))


def reader_label(world: World, actor: Character, origin: str) -> str:
    skills = ", ".join(f"{language(world, key)} {score}" for key, score in actor.known_languages.items())
    return tr("chronicle.reader", name=actor.name, culture=culture(world, actor.culture_key),
              site=world.location_name(origin), skills=skills or tr("chronicle.no_languages"))


def heading(world: World, archive: Archive, key: Key) -> str:
    item = archive.originals[key]
    return tr("chronicle.heading", year=item.event.year, site=world.location_name(key.site_id),
              culture=culture(world, item.tablet.culture_key), language=language(world, item.tablet.language_key))


def show_testimony(
    world: World, ctx: UIContext, testimony: dict[str, str], name: str, age: int, words: dict[str, str],
) -> None:
    verb = testimony["verb"]
    root = scribal_grammar(world).lexicon.roots[verb]
    meaning = (root.gloss_ja if get_locale() == "ja" else "") or root.gloss_en
    ctx.out.print_line(tr("chronicle.testimony", name=name, age=age, word=words[verb], meaning=meaning))


def show_original(world: World, archive: Archive, key: Key, ctx: UIContext) -> None:
    find = archive.finds[key]
    item = archive.originals[key]
    params = find.render_params
    ctx.out.print_heading(heading(world, archive, key))
    ctx.out.print_dim(tr("chronicle.find", year=find.year, age=find.year - item.event.year,
                         name=params["name"], site=world.location_name(key.site_id),
                         culture=culture(world, params["chronicle"]["culture"])))
    ctx.out.print_line(tr("chronicle.inscribed", surface=item.tablet.surface))
    for note in archive.notes[key]:
        receipt = note.render_params["chronicle"]
        method = tr("chronicle.method." + receipt["method"])
        if receipt["method"] == "reject":
            method = tr("chronicle.rejected_name", guess=receipt["guess"])
        ctx.out.print_dim(tr("chronicle.note", year=note.year, name=note.render_params["name"],
                             culture=culture(world, receipt["culture"]), method=method))
        if testimony := receipt.get("testimony"):
            show_testimony(world, ctx, testimony, note.render_params["name"], note.year - item.event.year,
                           receipt["words"])


def reference_titles(
    world: World, archive: Archive, key: Key, links: list[Reference],
) -> list[tuple[Key, str]]:
    rows = []
    for link in links:
        incoming = citation(link.source) == key
        note = link.reader if incoming else link.source
        page = citation(note)
        role = "chronicle.used_by" if incoming else "chronicle.cited"
        title = tr(role, name=note.render_params["name"], year=note.year, site=world.location_name(page.site_id),
                   layer=archive.originals[page].event.year, text=_translation(world, archive, page))
        data = link.reader.render_params["chronicle"]
        for root, proof in data.get("comparisons", {}).items():
            if proof["publication"] == link.source.record_id:
                title = tr("chronicle.word_pair", title=title, old=proof["form"],
                           new=proof.get("target_quote") or data["words"][root])
        rows.append((page, title))
    return rows


def _translation(world: World, archive: Archive, key: Key) -> str:
    if key not in archive.published:
        raise ValueError("Unpublished translation")
    item = archive.originals[key]
    return read_text(scribal_grammar(world), item.tablet, item.event.year).translation(get_locale())


def _show_clues(
    world: World, forms: dict[str, str], clues: dict[str, dict[str, Any]], ctx: UIContext,
) -> None:
    """Only forms already matched by a reader. No event names or hidden translations."""
    groups: dict[tuple[str, str], list[str]] = {}
    for root, clue in clues.items():
        known = language(world, clue["language"])
        old, today = forms[root], clue["modern"]
        if clue["transfers"]:
            route = loan_route(world, clue["transfers"])
            ctx.out.print_wrapped(tr("chronicle.clue." + clue["kind"], old=old, modern=today,
                                     language=known, route=route, quoted=clue.get("quotation")))
        else:
            pair = old if old == today else tr("chronicle.clue_pair", old=old, modern=today)
            groups.setdefault((clue["kind"], known), []).append(pair)
    for (kind, known), pairs in groups.items():
        ctx.out.print_dim(tr("chronicle.clue." + kind, language=known, pairs="  ·  ".join(pairs)))


def show_deliveries(world: World, archive: Archive, volumes: dict[str, str], ctx: UIContext) -> None:
    for publication, delivery in volumes.items():
        source = archive.studies[publication]
        ctx.out.print_dim(tr("chronicle.copy_of", year=source.year, name=source.render_params["name"]))
        for leg in archive.itinerary(delivery):
            params = leg.render_params
            ctx.out.print_dim(tr("chronicle.copy_leg", year=leg.year, name=params["name"],
                                 origin=world.location_name(params["from_location_id"]),
                                 target=world.location_name(params["to_location_id"])))


def show_citations(world: World, archive: Archive, reading: Reading, ctx: UIContext) -> None:
    show_deliveries(world, archive, reading.deliveries or {}, ctx)
    if reading.clues:
        _show_clues(world, reading.forms, {k: c.to_dict() for k, c in reading.clues.items()}, ctx)
    if reading.comparisons:
        show_comparisons(world, reading.forms, {k: p.to_dict() for k, p in reading.comparisons.items()}, ctx)
    referenced = {proof.publication for proof in (reading.comparisons or {}).values()}
    seen = set()
    for record_id in reading.citations:
        if record_id in referenced:
            continue
        note = world.get_event_by_id(record_id)
        if not note:
            raise ValueError("Missing published field note")
        key = citation(note)
        source = tr("chronicle.source", year=note.year, name=note.render_params["name"],
                    site=world.location_name(key.site_id), layer=archive.originals[key].event.year)
        if source not in seen:
            ctx.out.print_dim(source)
            seen.add(source)
        if reading.method == "parallel":
            ctx.out.print_line(tr("chronicle.inscribed", surface=archive.originals[key].tablet.surface))
            ctx.out.print_line(tr("chronicle.compare", text=_translation(world, archive, key)))


def status(world: World, archive: Archive, key: Key) -> str:
    if key in archive.published:
        return tr("chronicle.published")
    if key in archive.finds:
        return tr("chronicle.unread")
    if key in archive.reserved:
        return tr("chronicle.reserved")
    unlock = archive.originals[key].event.year + BURIAL_YEARS
    return tr("chronicle.unseen") if unlock <= world.year else tr("chronicle.young", year=unlock)


def thread_title(world: World, thread: Thread) -> str:
    if thread.reason == "same":
        return tr("chronicle.same")
    event = thread.event
    if thread.research:
        return tr("chronicle." + thread.reason, year=event.year, site=world.location_name(thread.copies[0].site_id),
                  reader=thread.research.render_params["name"], read=thread.research.year)
    if thread.reason == "source":
        return tr("chronicle.origin", year=event.year, site=world.location_name(thread.copies[0].site_id))
    if thread.reason in {"lesson", "later_use", "earlier_lesson", "recital"}:
        title = tr("chronicle." + thread.reason, year=event.year, site=world.location_name(thread.copies[0].site_id))
        if thread.forms:
            return tr("chronicle.lesson_forms", title=title, taught=thread.forms[0], used=thread.forms[1])
        return title
    if thread.reason == "arrival":
        return tr("chronicle.arrival_link", year=event.year, site=world.location_name(thread.copies[0].site_id))
    if thread.reason in {"word_source", "word_carrier"}:
        site = event.render_params.get("from_location_id") if event.kind == "route_reopened" else event.location_id
        return tr("chronicle." + thread.reason, year=event.year, site=world.location_name(site or ""))
    if "consignment" in event.render_params:
        return tr("chronicle.other_consignment", year=event.year,
                  origin=world.location_name(event.render_params["from_location_id"]),
                  target=world.location_name(event.render_params["to_location_id"]))
    if event.kind == "tablet_recited":
        return tr("chronicle.other_recital", year=event.year, site=world.location_name(thread.copies[0].site_id))
    if event.kind in {"migrant_speech", "word_taught"}:
        label = "chronicle.other_arrival" if event.kind == "migrant_speech" else "chronicle.other_lesson"
        return tr(label, year=event.year, site=world.location_name(thread.copies[0].site_id))
    if thread.reason == "interpreter":
        return tr("chronicle.interpreter", year=event.year, name=event.render_params["name"])
    if is_publication(event):
        return tr("chronicle.other_reading", year=event.year, name=event.render_params["name"],
                  layer=event.render_params["layer"], site=world.location_name(citation(event).site_id))
    text = (tr("chronicle.war_marker") if event.kind == "war_battle"
            else render_event_record(event, world=world))
    if thread.reason == "reversed":
        return tr("chronicle.reversal", year=event.year, text=text)
    return tr("chronicle.thread", year=event.year, text=text)


def _show_arrival(world: World, item: Original, grammar: LanguageGrammar, ctx: UIContext) -> None:
    out = ctx.out
    speech = item.event.render_params["arrival_speech"]
    written = grammar.retaining(item.tablet.retained)
    local = written.lexeme(item.tablet.language_key, "traveller", cursor=item.tablet.cursor)
    out.print_wrapped(tr("chronicle.arrival_words", name=item.event.render_params["name"],
                         donor=language(world, speech["donor"]), word=speech["form"],
                         recipient=language(world, local.language_key), local=local.surface))
    for change in world.language_evolution_history:
        if change.cause_event_id == item.event.record_id and change.kind == "borrowing":
            out.print_dim(tr("chronicle.arrival_adopted", year=change.year, old=local.surface,
                             word=change.payload["form"]))


def _show_evidence(world: World, archive: Archive, key: Key, ctx: UIContext) -> None:
    """Later turns cite the first reader's notes. Keep the original evidence visible."""
    forms = archive.published[key].render_params["chronicle"]["words"]
    clues: dict[str, dict[str, Any]] = {}
    comparisons: dict[str, dict[str, Any]] = {}
    deliveries: dict[str, str] = {}
    for step in archive.notes[key]:
        claim = step.render_params["chronicle"]
        deliveries.update(claim.get("deliveries", {}))
        for root, clue in claim.get("clues", {}).items():
            clues.setdefault(root, clue)
        for root, proof in claim.get("comparisons", {}).items():
            comparisons.setdefault(root, proof)
    _show_clues(world, forms, clues, ctx)
    show_comparisons(world, forms, comparisons, ctx)
    show_deliveries(world, archive, deliveries, ctx)
    volume = archive.published[key].record_id
    sites = [world.location_name(site) for site, books in archive.shelves.items() if volume in books]
    if len(sites) > 1:
        ctx.out.print_dim(tr("chronicle.shelves", sites=" · ".join(sites)))


def show_page(world: World, archive: Archive, key: Key, ctx: UIContext) -> list[Thread]:
    if key not in archive.published:
        raise ValueError("Missing publication")
    show_original(world, archive, key, ctx)
    out, item = ctx.out, archive.originals[key]
    grammar = scribal_grammar(world)
    text = read_text(grammar, item.tablet, item.event.year)
    _, parts, gloss, _ = text.lines(get_locale())
    if parts != text.surface:
        out.print_dim(tr("chronicle.parts", parts=parts))
    out.print_dim(tr("chronicle.gloss", gloss=gloss))
    out.print_success(tr("chronicle.translated", text=text.translation(get_locale())))
    if item.event.kind == "migrant_speech":
        _show_arrival(world, item, grammar, ctx)
    dialect = item.event.render_params.get("arrival_speech", {}).get("dialect", {})
    show_dialect(world, dialect.get("key", item.tablet.language_key), ctx, publication=archive.published[key].record_id)
    if "road_search" in item.event.render_params:
        show_message(world, grammar, item, ctx)
    if item.event.kind in {"word_taught", "tablet_recited"} and len(item.event.cause_event_ids) == 2:
        volume, delivery = item.event.cause_event_ids
        show_deliveries(world, archive, {volume: delivery}, ctx)
    _show_evidence(world, archive, key, ctx)
    show_local_usage(world, grammar, item, ctx)
    if item.event.location_id:
        names = dict(item.tablet.names)
        then = names.get("place", item.tablet.place_name)
        now = world.location_name(item.event.location_id)
        if then != now:
            out.print_dim(tr("chronicle.place", then=then, now=now))
    links = follow(archive, key, grammar)
    for link in links:
        if link.reason == "arrival" and link.copies[0] in archive.published:
            companion = link.copies[0]
            witness = archive.originals[companion]
            out.print_line(tr("chronicle.second_account", year=witness.event.year, surface=witness.tablet.surface,
                              site=world.location_name(companion.site_id)))
            out.print_line(tr("chronicle.compare", text=_translation(world, archive, companion)))
            _show_arrival(world, witness, grammar, ctx)
        if link.reason == "same":
            for copy in link.copies:
                if copy in archive.published:
                    other = archive.originals[copy].tablet
                    out.print_line(tr("chronicle.counterpart", culture=culture(world, other.culture_key),
                                      language=language(world, other.language_key), surface=other.surface))
                    out.print_line(tr("chronicle.compare", text=_translation(world, archive, copy)))
                else:
                    out.print_dim(tr("chronicle.entry", site=world.location_name(copy.site_id),
                                     status=status(world, archive, copy)))
    highlights = milestones(links)
    if highlights:
        out.print_heading(tr("chronicle.after"))
        for link in highlights:
            out.print_line(thread_title(world, link))
    return links


def dictionary(world: World, archive: Archive) -> list[tuple[Key, str]]:
    return [(entry.key, entry.title) for entry in entries(world, archive)]
