"""Keep a scribe's spelling separate from names in the event and its translation."""

from __future__ import annotations

from dataclasses import replace
import re
from typing import TYPE_CHECKING
import unicodedata

from ..language.naming import format_name

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.utterance import GlossedUtterance


# Frozen spellings, independent of the current UI locale and future translation edits.
_COURIERS = {"テス": "Tess", "イヴォ": "Ivo", "ミラ": "Mira"}
_MEDICINE = {"セルカ": "Selka", "ルイン": "Luin", "ローワン": "Rowan"}
_JAPANESE = re.compile(r"[\u3000-\u30ff\u31f0-\u31ff\u3400-\u9fff\uf900-\ufaff\uff01-\uff9f\U00020000-\U000323af]")
_KANA = {
    kana: roman
    for row, sounds in (
        ("アイウエオ", "a i u e o"), ("カキクケコ", "ka ki ku ke ko"), ("ガギグゲゴ", "ga gi gu ge go"),
        ("サシスセソ", "sa shi su se so"), ("ザジズゼゾ", "za ji zu ze zo"), ("タチツテト", "ta chi tsu te to"),
        ("ダヂヅデド", "da ji zu de do"), ("ナニヌネノ", "na ni nu ne no"), ("ハヒフヘホ", "ha hi fu he ho"),
        ("バビブベボ", "ba bi bu be bo"), ("パピプペポ", "pa pi pu pe po"), ("マミムメモ", "ma mi mu me mo"),
        ("ヤユヨ", "ya yu yo"), ("ラリルレロ", "ra ri ru re ro"), ("ワヰヱヲンヴ", "wa wi we o n vu"),
        ("ァィゥェォャュョヮヵヶ", "a i u e o ya yu yo wa ka ke"),
    )
    for kana, roman in zip(row, sounds.split(), strict=True)
}
_PAIRS = {
    "シェ": "she", "ジェ": "je", "チェ": "che", "ティ": "ti", "ディ": "di", "トゥ": "tu", "ドゥ": "du",
    "ウィ": "wi", "ウェ": "we", "ウォ": "wo", "ツァ": "tsa", "ツィ": "tsi", "ツェ": "tse", "ツォ": "tso",
}
for _char, _base in (("フ", "f"), ("ヴ", "v"), ("ク", "kw"), ("グ", "gw")):
    _PAIRS.update({_char + c: _base + _KANA[c] for c in "ァィェォ"})
for _char in "キギシジチヂニヒビピミリ":
    _stem = _KANA[_char][:-1]
    _PAIRS.update({_char + c: _stem + (_KANA[c][1:] if _stem in ("sh", "j", "ch") else _KANA[c])
                   for c in "ャュョ"})


def _has_japanese(name: str) -> bool:
    return not name.isascii() and _JAPANESE.search(name) is not None


def _kana(match: re.Match[str]) -> str:
    word = match.group()
    if word in _COURIERS:
        return _COURIERS[word]
    parts: list[str] = []
    doubled = False
    i = 0
    while i < len(word):
        char = word[i]
        pair = _PAIRS.get(word[i:i + 2])
        i += 2 if pair else 1
        if char == "ッ":
            doubled = True
            continue
        part = pair or _KANA.get(char)
        if char == "ー" and parts:
            part = parts[-1][-1]
        if not part:
            return word
        if doubled:
            parts.append("t" if part.startswith("ch") else part[0])
            doubled = False
        parts.append(part)
    return "".join(parts).capitalize() if parts and not doubled else word


def _spelling(grammar: LanguageGrammar, language: str, name: str, legacy: bool) -> str:
    word = unicodedata.normalize("NFKC", name).replace("・", " ")
    word = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in word)
    if not legacy and word in _MEDICINE:
        return _MEDICINE[word]
    spelling = re.sub("[ァ-ヶー]+", _kana, word).strip()
    if spelling and not _has_japanese(spelling):
        return spelling
    # No reading is supplied for e.g. kanji. Give the name a reproducible local
    # form from the same inventory as the scribe, without touching the world RNG.
    inventory = grammar.lexicon.inventory(language)
    return format_name(inventory.coin(language, "name", name) + inventory.coin(language, "name-end", name, short=True))


def spell_names(grammar: LanguageGrammar, text: GlossedUtterance, *, legacy: bool = False) -> GlossedUtterance:
    """Change just the written segments. Glosses and role hypotheses retain the attested names."""
    if not any(_has_japanese(name) for name in text.translation_params.values()):
        return text
    tokens = []
    for token in text.tokens:
        if token.root_keys == ("name",) and _has_japanese(token.surface):
            spelling = _spelling(grammar, text.language_key, token.surface, legacy)
            token = replace(token, surface=spelling, segments=(spelling,))
        tokens.append(token)
    return replace(text, tokens=tuple(tokens))
