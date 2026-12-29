"""What happened to a particular word after a scribe used it?"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterator

from .lexeme import DeletedRoot
from .loan_history import Loan, donor_prefix, loan_at, transmission

if TYPE_CHECKING:
    from .grammar import LanguageGrammar
    from .lexeme import Lexeme


@dataclass(frozen=True)
class WordChange:
    cursor: int
    year: int
    kind: str
    before: str | None
    after: str | None
    loan: Loan | None


def _form(grammar: LanguageGrammar, language: str, root: str, cursor: int) -> str | None:
    try:
        return grammar.lexeme(language, root, cursor=cursor).surface
    except DeletedRoot:
        return None


def changes_after(grammar: LanguageGrammar, word: Lexeme, written: int, year: int) -> Iterator[WordChange]:
    """Follow this meaning through local sound changes, gaps and replacements in event order."""
    language, root = word.language_key, word.root_key
    if grammar.history.stage(language, cursor=written).stage_id != word.stage_id:
        raise ValueError("The cited word does not belong to the written stage")
    before: str | None = word.surface
    for cursor, record in enumerate(grammar.history.history[written:], written + 1):
        if record.year > year:
            break
        if record.language_key != language:
            continue
        if record.kind != "sound" and (record.kind not in ("lexical", "borrowing")
                                       or record.payload["root_key"] != root):
            continue
        after = _form(grammar, language, root, cursor)
        if record.kind != "sound" or after != before:
            loan = loan_at(grammar, cursor) if record.kind == "borrowing" else None
            yield WordChange(cursor, record.year, record.kind, before, after, loan)
        before = after


def sounds_between(grammar: LanguageGrammar, start: int, end: int) -> Iterator[WordChange]:
    """The next transfer may cite an old written form, before later sound changes."""
    first, last = loan_at(grammar, start), loan_at(grammar, end)
    word = grammar.lexeme(first.change.language_key, first.change.payload["root_key"], cursor=start)
    limit = donor_prefix(last.change, end - 1)
    if start > limit or not last.carries(word):
        raise ValueError("Unconnected loan history")
    for change in changes_after(grammar, word, start, last.change.year):
        if change.cursor > limit:
            break
        if change.kind == "sound":
            yield change


def surviving_loans(grammar: LanguageGrammar, word: Lexeme, year: int) -> Iterator[tuple[Lexeme, tuple[Loan, ...]]]:
    """Trace transfers of this entry, including through an intermediary that since lost its copy."""
    history = grammar.history
    limit = next((n for n, r in enumerate(history.history) if r.year > year), len(history.history))
    for language in sorted(grammar.lexicon.languages):
        if history.splits.get(language, -1) >= limit:
            continue
        try:
            today = grammar.lexeme(language, word.root_key, cursor=limit)
        except DeletedRoot:
            continue
        if route := transmission(grammar, word, today, limit):
            # A loan can come home. Re-teaching an old spelling locally has no foreign leg.
            if language != word.language_key or any(r.source.language_key != language for r in route):
                yield today, route
