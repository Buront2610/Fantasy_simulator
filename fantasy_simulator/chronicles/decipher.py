"""Read a dated witness using only a reader's languages and *earlier* public notes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..language import features
from ..language.lexeme import DeletedRoot
from .archive import Archive, Key
from .grammar import read_text

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.grammar_schema import SyntaxProfile
    from ..language.utterance import GlossedUtterance
    from .model import Tablet


@dataclass(frozen=True)
class Reading:
    text: GlossedUtterance
    forms: dict[str, str]
    known: tuple[str, ...]
    order: str
    adposition: str
    method: str
    citations: tuple[str, ...]
    choices: tuple[str, ...]
    answer: str

    @property
    def unknown(self) -> tuple[str, ...]:
        return tuple(root for root in self.forms if root not in self.known)

    @property
    def pattern(self) -> str:
        return self.order + "/" + self.adposition

    @property
    def asks_destination(self) -> bool:
        return self.text.frame_key in {"annals_closed", "annals_open"}

    def infer_role(self) -> str | None:
        """Use the same ordered names and historical word order shown at the desk.

        The subject supplies a single name. On a road notice that is the
        departure point, so we want the other name. A wrong hypothesis (e.g.
        ambiguous repeated names) is excluded by the normal study process.
        """
        if not self.choices:
            return None
        subject_first = self.order.index("S") < self.order.index("O")
        return self.choices[0 if subject_first != self.asks_destination else -1]

    def gloss(self, locale: str) -> str:
        def gloss_token(token):
            meanings = token.glosses_ja if locale == "ja" else token.glosses
            return "-".join("…" if root in self.unknown else meaning
                            for root, meaning in zip(token.root_keys, meanings, strict=True))

        return "  ·  ".join(map(gloss_token, self.text.tokens))


def _legible(
    grammar: LanguageGrammar, tablet: Tablet, language: str, fluency: int,
    root: str, old: str, year: int, cursor: int,
) -> bool:
    if fluency < 35:
        return False
    try:
        new = grammar.lexeme(language, root, year=year, cursor=cursor).surface
    except DeletedRoot:
        return False
    if old == new:
        return True
    lexicon = grammar.lexicon
    first = lexicon.languages[tablet.language_key]
    second = lexicon.languages[language]
    if not first.family_key or first.family_key != second.family_key:
        return False
    left = features.segments(old, lexicon.inventory(tablet.language_key))
    right = features.segments(new, lexicon.inventory(language))
    return features.distance(left, right) <= (0.28 if fluency >= 75 else 0.12)


# The bystander's account of a battle identifies the belligerents but cannot
# supply the missing victor. Only equivalent or inverse voices are a key.
_INVERSE = ({"annals_victory", "annals_loss"}, {"annals_rescue", "annals_survival"},
            {"annals_challenge", "annals_summons"}, {"annals_treat", "annals_treated"},
            {"annals_late", "annals_waited"})


def _parallel(archive: Archive, key: Key) -> str | None:
    tablet = archive.originals[key].tablet
    for other, publication in archive.published.items():
        if other.source_id == key.source_id:
            pair = {tablet.frame_key, archive.originals[other].tablet.frame_key}
            if len(pair) == 1 or pair in _INVERSE:
                return publication.record_id
    return None


def _role_question(text: GlossedUtterance, tablet: Tablet) -> tuple[tuple[str, ...], str]:
    names = dict(tablet.names)
    # Ask about a subject, or the directional phrase on an impersonal road notice.
    answer = next(names[k] for k in ("first", "person", "ruler", "old", "there") if k in names)
    ordered = (form for token in text.tokens
               for root, form in zip(token.root_keys, token.underlying, strict=True) if root == "name")
    choices = tuple(dict.fromkeys(ordered))
    return choices, answer


def _native_syntax(
    grammar: LanguageGrammar, skills: dict[str, int], syntax: SyntaxProfile, language: str, year: int, cursor: int,
) -> bool:
    if skills.get(language, 0) < 75:
        return False
    current = grammar.syntax(language, year=year, cursor=cursor)
    return (syntax.clause_order, syntax.adposition) == (current.clause_order, current.adposition)


def _recognize(
    archive: Archive, tablet: Tablet, grammar: LanguageGrammar, forms: dict[str, str],
    skills: dict[str, int], year: int, cursor: int,
) -> tuple[list[str], list[str]]:
    language = tablet.language_key
    citations = []
    known = []
    for root, form in forms.items():
        if any(_legible(grammar, tablet, lang, score, root, form, year, cursor) for lang, score in skills.items()):
            known.append(root)
        elif previous := archive.words.get((language, root, form)):
            citations.append(previous)
            known.append(root)
    return known, citations


def analyse(
    archive: Archive, key: Key, grammar: LanguageGrammar, skills: dict[str, int], year: int, cursor: int,
) -> Reading:
    if key not in archive.finds or key in archive.published:
        raise ValueError("A reading requires an excavated, unpublished tablet")
    original = archive.originals[key]
    tablet = original.tablet
    language = tablet.language_key
    text = read_text(grammar, tablet, original.event.year)
    syntax = grammar.syntax(language, year=original.event.year, cursor=tablet.cursor)
    pattern = syntax.clause_order + "/" + syntax.adposition
    # Cite the dictionary form *at the time of writing*. Underlying stems predate
    # sound changes, while an affixed surface may also contain boundary effects.
    forms = {root: grammar.lexeme(language, root, year=original.event.year, cursor=tablet.cursor).surface
             for token in text.tokens for root in token.root_keys
             if root != "name" and root in grammar.lexicon.roots}
    known, citations = _recognize(archive, tablet, grammar, forms, skills, year, cursor)
    choices, answer = _role_question(text, tablet)
    native = _native_syntax(grammar, skills, syntax, language, year, cursor)
    if native and len(known) == len(forms):
        method = "fluent" if not citations else "lexicon"
    elif parallel := _parallel(archive, key):
        method = "parallel"
        citations = [parallel]
    elif len(known) < len(forms):
        method = "trace"
    elif pattern_note := archive.patterns.get((language, pattern)):
        method = "pattern"
        citations.append(pattern_note)
    elif len(choices) < 2 or answer not in choices:
        method = "lexicon"
    else:
        method = "roles"
        choices = tuple(name for name in choices if name not in archive.rejected(key))
    return Reading(text, forms, tuple(known), syntax.clause_order, syntax.adposition, method,
                   tuple(dict.fromkeys(citations)), choices if method == "roles" else (), answer)
