"""Which word in a scholar's own speech lets them recognize a historical stem?"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from ..language import features
from ..language.lexeme import DeletedRoot
from ..language.loan_history import transmission

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.lexeme import Lexeme


@dataclass(frozen=True)
class WordClue:
    kind: str
    language: str
    modern: str
    transfers: tuple[int, ...] = ()
    distance: int = 0
    quotation: str = ""

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        if not self.quotation:
            del data["quotation"]
        return {**data, "transfers": list(self.transfers)}


def _compare(
    grammar: LanguageGrammar, old: Lexeme, new: Lexeme, score: int, written: int, cursor: int, legacy: bool,
) -> WordClue | None:
    language, form = new.language_key, new.surface
    same = old.language_key == language
    if not legacy:
        path = transmission(grammar, old, new, cursor)
        if path:
            return WordClue("borrowed", language, form, tuple(t.cursor for t in path))
        path = transmission(grammar, new, old, written)
        if path:
            return WordClue("lent", language, form, tuple(t.cursor for t in path))
    if old.surface == form and (same or legacy):
        return WordClue("native" if same else "related", language, form)
    lexicon = grammar.lexicon
    family = lexicon.languages[old.language_key].family_key
    if not family or family != lexicon.languages[language].family_key:
        return None
    left = features.segments(old.surface, lexicon.inventory(old.language_key))
    right = features.segments(form, lexicon.inventory(language))
    distance = features.distance(left, right)
    if distance <= (0.28 if score >= 75 else 0.12):
        return WordClue("native" if same else "related", language, form, distance=round(100 * distance))
    return None


def recognize(
    grammar: LanguageGrammar, old: Lexeme, skills: dict[str, int], year: int, cursor: int, written: int,
    *, legacy: bool = False, local: dict[str, LanguageGrammar] | None = None,
) -> WordClue | None:
    """Prefer a speaker's own form, then an attested transfer, then a close relative."""
    candidates = []
    for language, score in skills.items():
        if score < 35:
            continue
        try:
            spoken = local.get(language, grammar) if local else grammar
            new = spoken.lexeme(language, old.root_key, year=year, cursor=cursor)
        except DeletedRoot:
            continue
        clue = _compare(grammar, old, new, score, written, cursor, legacy)
        if clue:
            candidates.append(clue)
    priority = {"native": 0, "borrowed": 1, "lent": 1, "related": 2}
    return min(candidates, default=None, key=lambda c: (
        priority[c.kind], c.distance, len(c.transfers), -skills[c.language], c.language,
    ))
