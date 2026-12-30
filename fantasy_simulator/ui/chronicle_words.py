"""Display learned stems, earlier translators' evidence and the fate of each entry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable, Iterator

from ..chronicles.archive import Archive, Key, citation
from ..chronicles.comparison import quotation
from ..chronicles.grammar import scribal_grammar
from ..i18n import get_locale, tr
from ..language.lexeme import DeletedRoot
from ..language.loan_history import TEACHING
from ..language.word_history import changes_after, sounds_between, surviving_loans
from ..world_language.regional import local_language
from .chronicle_usage import language as language, show_distribution

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.lexeme import Lexeme
    from ..world import World
    from ..world_event import WorldEventRecord
    from .ui_context import UIContext


def _teaching_route(world: World, cursor: int) -> str:
    change = world.language_evolution_history[cursor - 1]
    lesson = world.get_event_by_id(change.cause_event_id)
    publication = world.get_event_by_id(lesson.cause_event_ids[0]) if lesson else None
    if not lesson or not publication:
        raise ValueError("Missing teaching publication")
    key = citation(publication)
    original = world.get_event_by_id(key.source_id)
    if not original:
        raise ValueError("Missing source for a lesson")
    data = change.payload
    same = data["source_form"] == data["form"]
    detail = tr("chronicle.taught_same" if same else "chronicle.taught_as",
                year=change.year, speaker=lesson.render_params["name"], layer=original.year,
                site=world.location_name(key.site_id), source=data["source_form"],
                language=language(world, change.language_key), form=data["form"])
    if site := data.get("taught_at"):
        detail = tr("chronicle.taught_here", site=world.location_name(site), detail=detail)
    if lesson.render_params["lesson"].get("quoted"):
        return tr("chronicle.taught_quote", detail=detail, speaker=original.render_params["name"],
                  language=language(world, data["source_language_key"]))
    return detail


def loan_route(world: World, transfers: Iterable[int]) -> str:
    parts = []
    previous = 0
    for cursor in transfers:
        if previous:
            donor = world.language_evolution_history[previous - 1].language_key
            for sound in sounds_between(scribal_grammar(world), previous, cursor):
                parts.append(tr("chronicle.loan_sound", year=sound.year, language=language(world, donor),
                                old=sound.before, new=sound.after))
        previous = cursor
        change = world.language_evolution_history[cursor - 1]
        if change.cause_key == TEACHING:
            parts.append(_teaching_route(world, cursor))
            continue
        data = change.payload
        parts.append(tr("chronicle.loan_step", year=change.year,
                        donor=language(world, data["source_language_key"]), source=data["source_form"],
                        recipient=language(world, change.language_key), form=data["form"]))
    return "  ·  ".join(parts)


def show_comparisons(
    world: World, forms: dict[str, str], proofs: dict[str, dict[str, Any]], ctx: UIContext,
) -> None:
    for root, proof in proofs.items():
        local = forms[root]
        if quote := proof.get("target_quote"):
            local = tr("chronicle.bilingual", title=local, word=quote)
        label = "chronicle.quote_match" if proof.get("source_title") else "chronicle.match"
        ctx.out.print_wrapped(tr(label, old=local, year=proof["year"], title=proof.get("source_title"),
                                 language=language(world, proof["language"]), form=proof["form"]))
        source = world.get_event_by_id(proof["publication"])
        if source is None:
            raise ValueError("Missing comparative reading")
        ctx.out.print_dim(tr("chronicle.source", year=source.year, name=source.render_params["name"],
                             site=world.location_name(citation(source).site_id), layer=proof["year"]))
        if proof["transfers"]:
            ctx.out.print_dim(loan_route(world, proof["transfers"]))


@dataclass(frozen=True)
class Entry:
    key: Key
    root: str
    title: str
    quoted: bool = False


def _entry(
    world: World, grammar: LanguageGrammar, note: WorldEventRecord, layer: int, root: str, lang: str, old: str,
    *, quoted: bool = False, site: str = "",
) -> Entry:
    definition = grammar.lexicon.roots[root]
    meaning = (definition.gloss_ja if get_locale() == "ja" else "") or definition.gloss_en
    current = local_language(world, site) if site else lang
    try:
        modern = grammar.lexeme(current, root, year=world.year).surface
    except DeletedRoot:
        modern = tr("chronicle.lost")
    if quoted:
        old = tr("chronicle.quote_entry", word=old)
    if site:
        if current != lang:
            modern = tr("chronicle.word_child", language=language(world, current), word=modern)
        modern = tr("chronicle.word_here", site=world.location_name(site), word=modern)
    title = tr("chronicle.word", language=language(world, lang), gloss=meaning, old=old,
               layer=layer, new=modern, year=note.year, name=note.render_params["name"])
    return Entry(citation(note), root, title, quoted)


def entries(world: World, archive: Archive) -> Iterator[Entry]:
    grammar = scribal_grammar(world)
    for (lang, root, old), source in sorted(archive.words.items()):
        note = world.get_event_by_id(source)
        if note is None:
            raise ValueError("Missing lexicon entry")
        original = archive.originals[citation(note)]
        site = original.tablet.site_id
        usage = archive.usage
        if usage and (lang, root) in usage.words:
            current = usage.at_site(grammar, local_language(world, site), site)
            yield _entry(world, current, note, original.event.year, root, lang, old, site=site)
        else:
            yield _entry(world, grammar, note, original.event.year, root, lang, old)
    for (lang, old, _), key in sorted(archive.quotations.items()):
        layer = archive.originals[key].event.year
        yield _entry(world, grammar, archive.published[key], layer, "traveller", lang, old, quoted=True)


def _attested(
    world: World, grammar: LanguageGrammar, archive: Archive, entry: Entry,
) -> tuple[Lexeme, int]:
    original = archive.originals[entry.key]
    if entry.quoted:
        quote = quotation(grammar, original, entry.root)
        if not quote or entry.key not in archive.published:
            raise ValueError("A quotation requires a published translation")
        return quote.word, quote.cursor
    tablet = original.tablet
    word = grammar.retaining(tablet.retained).lexeme(tablet.language_key, entry.root, cursor=tablet.cursor)
    identity = (word.language_key, entry.root, word.surface)
    source = world.get_event_by_id(archive.words.get(identity, ""))
    if not source or citation(source) != entry.key or entry.key not in archive.finds:
        raise ValueError("A word history requires an earned dictionary entry")
    return word, tablet.cursor


def show_history(world: World, archive: Archive, entry: Entry, ctx: UIContext) -> None:
    """Follow one identified stem. The underlying event and its participants can still be hidden."""
    grammar = scribal_grammar(world)
    word, cursor = _attested(world, grammar, archive, entry)
    out = ctx.out
    out.print_heading(entry.title)
    if archive.usage and (word.language_key, entry.root) in archive.usage.words:
        show_distribution(world, ctx, entry=(word.language_key, entry.root), usage=archive.usage)
        out.print_dim(tr("chronicle.word_history_scope", language=language(world, word.language_key)))
    changes = list(changes_after(grammar, word, cursor, world.year))
    if not changes:
        out.print_dim(tr("chronicle.unchanged", year=archive.originals[entry.key].event.year, form=word.surface))
    for change in changes:
        prior = change.loan.previous if change.loan else None
        old = prior.surface if prior else change.before or tr("chronicle.lost")
        new = change.after or tr("chronicle.lost")
        if change.loan:
            detail = loan_route(world, [change.cursor])
            out.print_wrapped(tr("chronicle.replaced", old=old, route=detail) if change.before else detail)
        else:
            out.print_line(tr("chronicle.change." + change.kind, year=change.year, old=old, new=new))
    for current, route in surviving_loans(grammar, word, world.year):
        returned = current.language_key == word.language_key
        label = "chronicle.returned" if returned else "chronicle.abroad"
        year = route[-1].change.year if returned else world.year
        form = route[-1].change.payload["form"] if returned else current.surface
        out.print_wrapped(tr(label, old=word.surface, new=form,
                             language=language(world, current.language_key), year=year))
        out.print_dim(loan_route(world, (step.cursor for step in route)))
