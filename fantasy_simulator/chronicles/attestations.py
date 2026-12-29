"""Find a dated use of the specific word introduced at a lesson."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterator

from ..language.loan_history import TEACHING, loan_chain
from .comparison import quotation
from .grammar import FRAMES

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.lexeme import Lexeme
    from .archive import Archive, Key, Original


def _uses(grammar: LanguageGrammar, item: Original, roots: set[str]) -> Iterator[tuple[Lexeme, int]]:
    """Scribal names and coincidental substrings in the text never count as uses."""
    tablet = item.tablet
    for root in sorted(roots.intersection(FRAMES[tablet.frame_key].roles.values())):
        yield grammar.lexeme(tablet.language_key, root, cursor=tablet.cursor), tablet.cursor
        if quote := quotation(grammar, item, root):
            yield quote.word, quote.cursor


def _lessons(grammar: LanguageGrammar, item: Original, roots: set[str]) -> Iterator[tuple[str, str]]:
    for word, cursor in _uses(grammar, item, roots):
        for loan in loan_chain(grammar, word, cursor):
            if loan.change.cause_key == TEACHING:
                yield loan.change.cause_event_id, word.surface


def _later_uses(grammar: LanguageGrammar, archive: Archive, origin: Original) -> Iterator[tuple[Key, str]]:
    roots = {origin.event.render_params["lesson"]["root"]}
    for other, item in archive.originals.items():
        if item.event.year < origin.event.year:
            continue
        for lesson_id, form in _lessons(grammar, item, roots):
            if lesson_id == origin.event.record_id:
                yield other, form if other in archive.published else ""
                break


def attestations(grammar: LanguageGrammar, archive: Archive, key: Key) -> Iterator[tuple[Key, str]]:
    """Point to deposits in both directions. Only an earned pair may show the matching form."""
    if key not in archive.published:
        raise ValueError("Missing publication")
    origin = archive.originals[key]
    if origin.event.kind == TEACHING:
        yield from _later_uses(grammar, archive, origin)
        return
    roots = set(archive.published[key].render_params["chronicle"]["words"])
    lessons = dict(_lessons(grammar, origin, roots))
    if not lessons:
        return
    for candidate in archive.originals:
        if candidate.source_id in lessons:
            yield candidate, lessons[candidate.source_id] if candidate in archive.published else ""
