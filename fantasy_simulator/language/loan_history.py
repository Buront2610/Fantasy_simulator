"""Recover a dated transfer and test which word survives later sound changes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterator

from .lexeme import DeletedRoot, Lexeme

if TYPE_CHECKING:
    from .grammar import LanguageGrammar
    from .state import LanguageEvolutionRecord


TEACHING = "word_taught"


def donor_prefix(change: LanguageEvolutionRecord, index: int) -> int:
    """Speech is contemporary. A word taught from a tablet cites the exact written stage."""
    value = change.payload.get("source_cursor")
    if change.cause_key != TEACHING:
        if value is not None:
            raise ValueError("Only a tablet can supply an earlier donor stage")
        return index
    if (change.kind != "borrowing" or not change.cause_event_id or not isinstance(value, str)
            or not value.isascii() or not value.isdecimal() or len(value) > len(str(index))
            or str(int(value)) != value or int(value) > index):
        raise ValueError("Invalid written source cursor")
    return int(value)


def _limit(change: LanguageEvolutionRecord, field: str, prefix: int) -> int:
    value = change.payload[field]
    if (change.cause_key != TEACHING or not isinstance(value, str) or not value.isascii()
            or not value.isdecimal() or len(value) > len(str(prefix)) or str(int(value)) != value
            or int(value) >= prefix):
        raise ValueError("Invalid local entry in word history")
    return int(value)


def donor_word(grammar: LanguageGrammar, change: LanguageEvolutionRecord, index: int) -> Lexeme:
    """Reconstruct the precise spoken or written entry, including provincial usage."""
    prefix = donor_prefix(change, index)
    data = change.payload
    root = data["source_root_key"]
    if "previous_limit" in data:
        _limit(change, "previous_limit", index)
    if "source_limit" in data:
        grammar = grammar.retaining(((root, _limit(change, "source_limit", prefix)),))
    stage = grammar.history.stage(data["source_language_key"], cursor=prefix)
    source = grammar.lexicon.lookup(stage, root)
    if not stage.matches(data["source_stage_id"]) or source.surface != data["source_form"]:
        raise ValueError("Lexical source does not match the donor at the time of the change")
    return source


@dataclass(frozen=True)
class Loan:
    cursor: int
    change: LanguageEvolutionRecord
    source: Lexeme
    previous: Lexeme | None

    def carries(self, word: Lexeme | None) -> bool:
        """The same entry in a growing lineage keeps its introduction step even as its sound changes."""
        return (word is not None and self.source.language_key == word.language_key
                and self.source.root_key == word.root_key and self.source.introduced == word.introduced)

    def surviving_form(self, grammar: LanguageGrammar, year: int) -> str | None:
        """A later replacement, even a homograph, ends this particular line of descent."""
        if year < self.change.year:
            return None
        stage = grammar.history.stage(self.change.language_key, year=year)
        try:
            word = grammar.lexicon.lookup(stage, self.change.payload["root_key"])
        except DeletedRoot:
            return None
        return word.surface if stage.steps[word.introduced].cursor == self.cursor else None


def loan_at(grammar: LanguageGrammar, cursor: int) -> Loan:
    """Read both sides immediately before the loan. Several changes can share a year."""
    records = grammar.history.history
    if type(cursor) is not int or not 1 <= cursor <= len(records) or records[cursor - 1].kind != "borrowing":
        raise ValueError("Expected a borrowing at the supplied history cursor")
    change = records[cursor - 1]
    data = change.payload
    source = donor_word(grammar, change, cursor - 1)
    if "previous_limit" in data:
        grammar = grammar.retaining(((data["root_key"], int(data["previous_limit"])),))
    try:
        previous = grammar.lexeme(change.language_key, data["root_key"], cursor=cursor - 1)
    except DeletedRoot:
        # A loan can fill a gap left by complete loss of the old form.
        previous = None
    return Loan(cursor, change, source, previous)


def transmission(grammar: LanguageGrammar, source: Lexeme, descendant: Lexeme, cursor: int) -> tuple[Loan, ...]:
    """Follow attested loans backwards, stopping at a replacement or change of meaning.

    Each hop refers to a strictly earlier snapshot, including loans in one year.
    Only the specific entry that the source represents qualifies, never a homograph.
    """
    if descendant.root_key != source.root_key:
        return ()
    chain = []
    for loan in loan_chain(grammar, descendant, cursor):
        chain.append(loan)
        if loan.carries(source):
            return tuple(reversed(chain))
    return ()


def loan_chain(grammar: LanguageGrammar, word: Lexeme, cursor: int) -> Iterator[Loan]:
    """Walk back through the loans of one meaning, most recent first."""
    root = word.root_key
    while word.root_key == root:
        stage = grammar.history.stage(word.language_key, cursor=cursor)
        if stage.stage_id != word.stage_id:
            raise ValueError("Loan descendant does not belong to the requested stage")
        entry = stage.steps[word.introduced]
        if not entry.change or entry.change.kind != "borrowing":
            break
        loan = loan_at(grammar, entry.cursor)
        yield loan
        word, cursor = loan.source, donor_prefix(loan.change, loan.cursor - 1)
