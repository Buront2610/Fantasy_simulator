"""Find a dated use of the specific word introduced at a lesson."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterator

from ..language.loan_history import TEACHING, loan_chain
from .comparison import quotation
from .grammar import FRAMES

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.lexeme import Lexeme
    from ..world_event.models import WorldEventRecord
    from .archive import Archive, Key, Original


def _uses(grammar: LanguageGrammar, item: Original, roots: set[str]) -> Iterator[tuple[Lexeme, int]]:
    """Scribal names and coincidental substrings in the text never count as uses."""
    tablet = item.tablet
    local = grammar.retaining(tablet.retained)
    for root in sorted(roots.intersection(FRAMES[tablet.frame_key].roles.values())):
        yield local.lexeme(tablet.language_key, root, cursor=tablet.cursor), tablet.cursor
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


def _voices(
    grammar: LanguageGrammar, arrivals: dict[str, Original], note: WorldEventRecord,
) -> Iterator[Key]:
    """Only the two arrivals that supplied this particular clue can qualify."""
    data = note.render_params["chronicle"]
    for evidence in ("clues", "comparisons"):
        proof = data.get(evidence, {}).get("traveller", {})
        for cursor in proof.get("transfers", ()):
            change = grammar.history.history[cursor - 1]
            second = arrivals.get(change.cause_event_id)
            if not second or change.cause_key != "migrant_speech":
                continue
            earlier = second.event.render_params["arrival_speech"]["earlier"]
            for entry in (second, arrivals.get(earlier)):
                if (entry and note.primary_actor_id and entry.event.primary_actor_id == note.primary_actor_id
                        and entry.event.absolute_day <= note.absolute_day):
                    yield entry.key


def reader_visits(
    grammar: LanguageGrammar, archive: Archive, key: Key,
) -> Iterator[tuple[Key, Key, WorldEventRecord]]:
    """Join an earned reading to the researcher's own contribution to a loan."""
    if key not in archive.published:
        raise ValueError("Missing publication")
    arrivals = {k.source_id: item for k, item in archive.originals.items() if item.event.kind == "migrant_speech"}
    if not arrivals:
        return
    visited = set()
    for page in archive.published:
        if page != key and key.source_id not in arrivals:
            continue
        for note in archive.notes[page]:
            for visit in _voices(grammar, arrivals, note):
                if page == visit or key not in (page, visit) or (page, visit) in visited:
                    continue
                visited.add((page, visit))
                yield page, visit, note
