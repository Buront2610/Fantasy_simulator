"""Portable historical readings: keep the date, form and interlinear notes."""

from __future__ import annotations

from dataclasses import dataclass

from ..content.setting_bundle import default_aethoria_bundle
from ..i18n import tr_for_locale
from ..language.grammar import LanguageGrammar
from ..language.grammar_schema import collection, mapping, require_key
from ..language.utterance import GlossedUtterance

LANGUAGES = ("aethic_common", "sindral")
ROOTS = ("dawn", "rain", "cold")  # "Cold" is the frost card's mnemonic, not a literal translation.
OATH = "keepers_oath"
# Two readings of one promise. The text itself cannot certify either outcome.
INTERPRETATIONS = (("noa", "mill.oath.noa"), ("yul", "mill.oath.yul"))


@dataclass(frozen=True)
class CardNote:
    ja: str
    en: str

    def to_dict(self) -> dict[str, str]:
        return {"ja": self.ja, "en": self.en}

    @classmethod
    def from_dict(cls, data: object) -> CardNote:
        fields = mapping(data, "workshop note")
        return cls(require_key(fields.get("ja"), "Japanese note"), require_key(fields.get("en"), "English note"))


@dataclass(frozen=True)
class Heading:
    root: str
    year: int
    forms: tuple[str, str]
    notes: tuple[CardNote, CardNote]

    def to_dict(self) -> dict:
        return {"root": self.root, "year": self.year, "forms": list(self.forms),
                "notes": [note.to_dict() for note in self.notes]}

    @classmethod
    def from_dict(cls, data: object) -> Heading:
        fields = mapping(data, "heading")
        forms = collection(fields["forms"], "forms")
        notes = collection(fields["notes"], "notes")
        year = fields["year"]
        if len(forms) != 2 or len(notes) != 2 or type(year) is not int:
            raise ValueError("Invalid heading")
        return cls(require_key(fields["root"], "root"), year,
                   (require_key(forms[0], "Aethic form"), require_key(forms[1], "Sindral form")),
                   (CardNote.from_dict(notes[0]), CardNote.from_dict(notes[1])))


@dataclass(frozen=True)
class HistoricalTexts:
    oaths: tuple[GlossedUtterance, ...]
    headings: tuple[Heading, ...]

    def to_dict(self) -> dict:
        return {
            "oaths": [oath.to_dict() for oath in self.oaths],
            "headings": [heading.to_dict() for heading in self.headings],
            "interpretations": [list(item) for item in INTERPRETATIONS],
        }

    @classmethod
    def from_dict(cls, data: object, first_year: int) -> HistoricalTexts:
        fields = mapping(data, "historical texts")
        oaths = tuple(GlossedUtterance.from_dict(item) for item in collection(fields["oaths"], "oaths"))
        headings = tuple(Heading.from_dict(item) for item in collection(fields["headings"], "headings"))
        if tuple((item.language_key, item.frame_key, item.year) for item in oaths) != tuple(
            (lang, OATH, first_year) for lang in LANGUAGES
        ):
            raise ValueError("Oath date or language disagrees")
        if any(oath.translation_key != f"utterance.{OATH}" or oath.translation_params for oath in oaths):
            raise ValueError("Unexpected translation for oath")
        if tuple((item.root, item.year) for item in headings) != tuple(
            (root, first_year + index) for index, root in enumerate(ROOTS)
        ):
            raise ValueError("Heading date or root disagrees")
        return cls(oaths, headings)


def _note(fruit: str, author: str) -> CardNote:
    key = f"mill.card.{fruit}.{author}"
    return CardNote(tr_for_locale("ja", key), tr_for_locale("en", key))


def compose(first_year: int) -> HistoricalTexts:
    grammar = LanguageGrammar(default_aethoria_bundle().world_definition)
    oaths = tuple(grammar.utterance(lang, OATH, year=first_year) for lang in LANGUAGES)
    headings = []
    for index, root in enumerate(ROOTS):
        year = first_year + index
        left = grammar.lexeme(LANGUAGES[0], root, year=year).surface
        right = grammar.lexeme(LANGUAGES[1], root, year=year).surface
        fruit = "frost" if root == "cold" else root
        headings.append(Heading(root, year, (left, right), (_note(fruit, "noa"), _note(fruit, "yul"))))
    return HistoricalTexts(oaths, tuple(headings))
