"""Read another tablet with evidence from an earlier decipherment."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from ..language.loan_history import transmission

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.lexeme import Lexeme
    from .archive import Archive


@dataclass(frozen=True)
class Comparison:
    publication: str
    year: int
    language: str
    form: str
    transfers: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return {**asdict(self), "transfers": list(self.transfers)}


def compare(
    archive: Archive, grammar: LanguageGrammar, word: Lexeme, written: int,
) -> Comparison | None:
    """A translation of another text can bridge a change that nobody alive remembers.

    Exact entries already work from partial notes. For differences in sound or
    language require a *published* reading and continuity of the specific entry.
    Language family, similar spelling and a shared meaning alone are insufficient.
    """
    root = word.root_key
    matches = []
    for key, publication in archive.published.items():
        if root not in publication.render_params["chronicle"]["words"]:
            continue
        other = archive.originals[key]
        language, cursor = other.tablet.language_key, other.tablet.cursor
        attested = grammar.lexeme(language, root, year=other.event.year, cursor=cursor)
        transfers: tuple[int, ...] = ()
        if language != word.language_key or word.introduced != attested.introduced:
            path = transmission(grammar, word, attested, cursor) or transmission(grammar, attested, word, written)
            if not path:
                continue
            transfers = tuple(loan.cursor for loan in path)
        matches.append(Comparison(publication.record_id, other.event.year, language, attested.surface, transfers))
    return min(matches, key=lambda proof: len(proof.transfers), default=None)
