"""Display learned stems, earlier translators' evidence and the fate of each entry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable, Iterator

from ..chronicles.archive import Archive, Key, citation
from ..chronicles.grammar import scribal_grammar
from ..i18n import get_locale, tr
from ..language.lexeme import DeletedRoot
from ..language.loan_history import TEACHING
from ..language.word_history import changes_after, surviving_loans

if TYPE_CHECKING:
    from ..world import World
    from .ui_context import UIContext


def language(world: World, key: str) -> str:
    languages = world._setting_bundle.world_definition.languages
    return next((item.display_name for item in languages if item.language_key == key), key)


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
    return tr("chronicle.taught_same" if same else "chronicle.taught_as",
              year=change.year, speaker=lesson.render_params["name"], layer=original.year,
              site=world.location_name(key.site_id), source=data["source_form"],
              language=language(world, change.language_key), form=data["form"])


def loan_route(world: World, transfers: Iterable[int]) -> str:
    parts = []
    for cursor in transfers:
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


def entries(world: World, archive: Archive) -> Iterator[Entry]:
    grammar = scribal_grammar(world)
    for (lang, root, old), source in sorted(archive.words.items()):
        note = world.get_event_by_id(source)
        if note is None:
            raise ValueError("Missing lexicon entry")
        definition = grammar.lexicon.roots[root]
        meaning = (definition.gloss_ja if get_locale() == "ja" else "") or definition.gloss_en
        try:
            modern = grammar.lexeme(lang, root, year=world.year).surface
        except DeletedRoot:
            modern = tr("chronicle.lost")
        key = citation(note)
        layer = archive.originals[key].event.year
        title = tr("chronicle.word", language=language(world, lang), gloss=meaning, old=old,
                   layer=layer, new=modern, year=note.year, name=note.render_params["name"])
        yield Entry(key, root, title)


def show_history(world: World, archive: Archive, entry: Entry, ctx: UIContext) -> None:
    """Follow one identified stem. The underlying event and its participants can still be hidden."""
    original = archive.originals[entry.key]
    tablet = original.tablet
    grammar = scribal_grammar(world)
    word = grammar.lexeme(tablet.language_key, entry.root, cursor=tablet.cursor)
    identity = (word.language_key, entry.root, word.surface)
    source = world.get_event_by_id(archive.words.get(identity, ""))
    if not source or citation(source) != entry.key or entry.key not in archive.finds:
        raise ValueError("A word history requires an earned dictionary entry")
    out = ctx.out
    out.print_heading(entry.title)
    changes = list(changes_after(grammar, word, tablet.cursor, world.year))
    if not changes:
        out.print_dim(tr("chronicle.unchanged", year=original.event.year, form=word.surface))
    for change in changes:
        old = change.before or tr("chronicle.lost")
        new = change.after or tr("chronicle.lost")
        if change.loan:
            detail = loan_route(world, [change.cursor])
            out.print_wrapped(tr("chronicle.replaced", old=old, route=detail) if change.before else detail)
        else:
            out.print_line(tr("chronicle.change." + change.kind, year=change.year, old=old, new=new))
    for current, route in surviving_loans(grammar, word, world.year):
        out.print_wrapped(tr("chronicle.abroad", old=word.surface, new=current.surface,
                             language=language(world, current.language_key), year=world.year))
        out.print_dim(loan_route(world, (step.cursor for step in route)))
