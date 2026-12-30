"""A reader can check a dated entry against a published inscription, including its direct quotations."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from ..language.loan_history import transmission
from .word_clues import WordClue, recognize

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.lexeme import Lexeme
    from .archive import Archive, Original


@dataclass(frozen=True)
class Comparison:
    publication: str
    year: int
    language: str
    form: str
    transfers: tuple[int, ...]
    target_quote: str = ""
    source_title: str = ""

    def to_dict(self) -> dict[str, object]:
        data = {**asdict(self), "transfers": list(self.transfers)}
        return {k: v for k, v in data.items() if v != ""}


@dataclass(frozen=True)
class Quotation:
    word: Lexeme
    cursor: int

    def clue(
        self, grammar: LanguageGrammar, skills: dict[str, int], year: int, cursor: int, *, loans: bool = True,
    ) -> WordClue | None:
        language = self.word.language_key
        own = {language: skills.get(language, 0)}
        clue = recognize(grammar, self.word, own, year, cursor, self.cursor)
        if clue and grammar.lexeme(language, self.word.root_key, cursor=cursor).introduced == self.word.introduced:
            return WordClue("quotation", language, clue.modern, distance=clue.distance)
        if not loans:
            return None
        # Prefer the traveller's own language, even if the word made a longer round trip.
        # A replacement that only sounds similar cannot authenticate a quotation.
        if not clue or not clue.transfers:
            others = {key: score for key, score in skills.items() if key != language}
            clue = recognize(grammar, self.word, others, year, cursor, self.cursor)
        if not clue or not clue.transfers:
            return None
        return WordClue("quotation_loan", clue.language, clue.modern, clue.transfers, quotation=self.word.surface)


def quotation(grammar: LanguageGrammar, original: Original, root: str) -> Quotation | None:
    """Only the explicit paired title on the clay supplies the bilingual evidence."""
    if root != "traveller" or original.tablet.frame_key != "annals_arrival_quote":
        return None
    data = original.event.render_params["arrival_speech"]
    word = grammar.lexeme(data["donor"], root, year=original.event.year, cursor=data["cursor"])
    if dict(original.tablet.names).get("word") != word.surface:
        raise ValueError("Unattested migrant quotation")
    return Quotation(word, data["cursor"])


def _route(
    word: Lexeme, written: int, attested: Lexeme, cursor: int, grammar: LanguageGrammar,
) -> tuple[int, ...] | None:
    if word.language_key == attested.language_key and word.introduced == attested.introduced:
        return ()
    path = transmission(grammar, word, attested, cursor) or transmission(grammar, attested, word, written)
    return tuple(loan.cursor for loan in path) if path else None


def compare(
    archive: Archive, grammar: LanguageGrammar, word: Lexeme, written: int, quote: Quotation | None = None,
) -> Comparison | None:
    """Exact entries work from partial notes. Cross-language evidence needs a published translation."""
    root = word.root_key
    targets = [(word, written, "")]
    if quote:
        targets.append((quote.word, quote.cursor, quote.word.surface))
    matches = []
    for key, publication in archive.published.items():
        if root not in publication.render_params["chronicle"]["words"]:
            continue
        other = archive.originals[key]
        language, cursor = other.tablet.language_key, other.tablet.cursor
        local = grammar.retaining(other.tablet.retained).lexeme(language, root, year=other.event.year, cursor=cursor)
        sources = [(local, cursor, "")]
        if cited := quotation(grammar, other, root):
            sources.append((cited.word, cited.cursor, local.surface))
        for target, date, target_quote in targets:
            for source, at, title in sources:
                route = _route(target, date, source, at, grammar)
                if route is not None:
                    matches.append(Comparison(publication.record_id, other.event.year, source.language_key,
                                              source.surface, route, target_quote, title))
    return min(matches, key=lambda m: len(m.transfers) + bool(m.source_title) + bool(m.target_quote), default=None)
