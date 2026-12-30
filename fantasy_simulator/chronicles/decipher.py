"""Read a dated witness using only a reader's languages and *earlier* public notes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .accounts import participants
from .archive import Archive, Key
from .comparison import Comparison, compare, quotation
from .grammar import FRAMES, read_text
from .word_clues import WordClue, recognize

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
    clues: dict[str, WordClue] | None = None
    comparisons: dict[str, Comparison] | None = None
    quote_loans: bool = False
    deliveries: dict[str, str] | None = None
    testimony: dict[str, str] | None = None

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


# The bystander's account of a battle identifies the belligerents but cannot
# supply the missing victor. Only equivalent or inverse voices are a key.
_INVERSE = ({"annals_victory", "annals_loss"}, {"annals_rescue", "annals_survival"},
            {"annals_challenge", "annals_summons"}, {"annals_treat", "annals_treated"},
            {"annals_late", "annals_waited"},
            *({"annals_carry_" + goods, "annals_give_" + goods} for goods in ("bread", "iron", "salt")))


def _parallel(archive: Archive, key: Key) -> str | None:
    tablet = archive.originals[key].tablet
    for other, publication in archive.published.items():
        if other.source_id == key.source_id:
            pair = {t.frame_key.removesuffix("_dose") for t in (tablet, archive.originals[other].tablet)}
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
    archive: Archive, key: Key, grammar: LanguageGrammar, skills: dict[str, int], year: int, cursor: int,
    text: GlossedUtterance, legacy: bool, references: dict[str, Comparison] | None, quote_loans: bool,
) -> tuple[dict[str, str], list[str], list[str], dict[str, WordClue]]:
    original = archive.originals[key]
    tablet = original.tablet
    language = tablet.language_key
    # Cite the dictionary form *at the time of writing*. Underlying stems predate
    # sound changes, while an affixed surface may also contain boundary effects.
    written = grammar.retaining(tablet.retained)
    words = {root: written.lexeme(language, root, year=original.event.year, cursor=tablet.cursor)
             for token in text.tokens for root in token.root_keys
             if root not in ("name", "quote") and root in grammar.lexicon.roots}
    forms = {root: word.surface for root, word in words.items()}
    local = archive.local_speech(grammar, cursor)
    known, citations = [], []
    clues: dict[str, WordClue] = {}
    for root, word in words.items():
        quote = None if legacy else quotation(grammar, original, root)
        # A quoted name gives two independent readings. Check the visitor's
        # history before asking a local speaker, or a surviving provincial
        # title can conceal the return of a word borrowed across languages.
        clue = recognize(grammar, word, skills, year, cursor, tablet.cursor, legacy=legacy,
                         local=None if quote else local)
        if not clue and quote:
            clue = quote.clue(grammar, skills, year, cursor, loans=quote_loans)
            if not clue and local:
                clue = recognize(grammar, word, skills, year, cursor, tablet.cursor, local=local)
        if clue:
            clues[root] = clue
            known.append(root)
        elif previous := archive.words.get((language, root, word.surface)):
            citations.append(previous)
            known.append(root)
        elif references is not None and (proof := compare(archive, grammar, word, tablet.cursor, quote)):
            references[root] = proof
            citations.append(proof.publication)
            known.append(root)
    return forms, known, citations, clues


def _recall(
    archive: Archive, key: Key, reader: str, text: GlossedUtterance, known: list[str], parallel: str | None,
) -> dict[str, str] | None:
    """People can recognize their own episode, even on the other family's tablet.

    Only the predicate is supplied. Who the scribe put first, the case markers,
    the word for the medicine and every other unknown still need evidence.
    """
    if not reader or parallel:
        return None
    original = archive.originals[key]
    if reader in archive.deceased or reader not in (participants(original.event) or ()):
        return None
    if len({token.surface for token in text.tokens if token.root_keys == ("name",)}) != 3:
        return None
    verb = FRAMES[original.tablet.frame_key].predicate
    if verb in known:
        return None
    known.append(verb)
    return {"person": reader, "verb": verb}


def analyse(
    archive: Archive, key: Key, grammar: LanguageGrammar, skills: dict[str, int], year: int, cursor: int,
    *, legacy: bool = False, compare_texts: bool = True, quote_loans: bool = True, witness: str = "",
) -> Reading:
    if key not in archive.finds or key in archive.published:
        raise ValueError("A reading requires an excavated, unpublished tablet")
    original = archive.originals[key]
    tablet = original.tablet
    language = tablet.language_key
    text = read_text(grammar, tablet, original.event.year)
    syntax = grammar.syntax(language, year=original.event.year, cursor=tablet.cursor)
    pattern = syntax.clause_order + "/" + syntax.adposition
    parallel = _parallel(archive, key)
    references: dict[str, Comparison] | None = {} if compare_texts and not legacy else None
    quote_loans = quote_loans and not legacy and tablet.frame_key == "annals_arrival_quote"
    forms, known, citations, clues = _recognize(
        archive, key, grammar, skills, year, cursor, text, legacy, None if parallel else references, quote_loans,
    )
    testimony = _recall(archive, key, witness, text, known, parallel)
    choices, answer = _role_question(text, tablet)
    native = _native_syntax(grammar, skills, syntax, language, year, cursor)
    if native and len(known) == len(forms):
        method = "fluent" if not citations else "lexicon"
    elif parallel:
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
                   tuple(dict.fromkeys(citations)), choices if method == "roles" else (), answer,
                   None if legacy else clues, references, quote_loans, archive.cited_deliveries(citations), testimony)
