"""Portable readings: surface, aligned morphemes, immutable glosses and translation key."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from ..i18n import tr_for_locale
from .grammar_schema import collection, mapping, require_key, strings


def _vector(value: object, label: str) -> tuple[str, ...]:
    return tuple(require_key(item, label) for item in collection(value, label))


@dataclass(frozen=True)
class GlossedToken:
    surface: str
    segments: tuple[str, ...]
    glosses: tuple[str, ...]
    glosses_ja: tuple[str, ...]
    root_keys: tuple[str, ...]
    underlying: tuple[str, ...]

    def __post_init__(self) -> None:
        require_key(self.surface, "surface")
        rows = (self.segments, self.glosses, self.glosses_ja, self.root_keys, self.underlying)
        if not self.segments or len({len(row) for row in rows}) != 1:
            raise ValueError("Unaligned gloss rows")
        if "".join(part for part in self.segments if part != "Ø") != self.surface:
            raise ValueError("Surface and segments disagree")

    def to_dict(self) -> dict[str, object]:
        return {"surface": self.surface, "segments": list(self.segments), "glosses": list(self.glosses),
                "glosses_ja": list(self.glosses_ja), "root_keys": list(self.root_keys),
                "underlying": list(self.underlying)}

    @classmethod
    def from_dict(cls, data: object) -> GlossedToken:
        fields = mapping(data, "token")
        return cls(require_key(fields.get("surface"), "surface"),
                   _vector(fields.get("segments"), "segments"),
                   _vector(fields.get("glosses"), "glosses"),
                   _vector(fields.get("glosses_ja"), "glosses_ja"),
                   _vector(fields.get("root_keys"), "root_keys"),
                   _vector(fields.get("underlying"), "underlying"))


@dataclass(frozen=True)
class GlossedWord:
    tokens: tuple[GlossedToken, ...]

    @property
    def surface(self) -> str:
        return " ".join(token.surface for token in self.tokens)


@dataclass(frozen=True)
class GlossedUtterance:
    language_key: str
    frame_key: str
    year: int
    tokens: tuple[GlossedToken, ...]
    translation_key: str
    stage_id: str
    translation_params: Mapping[str, str] = field(default_factory=dict)

    @property
    def surface(self) -> str:
        return " ".join(token.surface for token in self.tokens)

    def translation(self, locale: str) -> str:
        return tr_for_locale(locale, self.translation_key, **self.translation_params)

    def lines(self, locale: str = "en") -> tuple[str, str, str, str]:
        gloss = (t.glosses_ja if locale == "ja" else t.glosses for t in self.tokens)
        return (self.surface, " ".join("-".join(t.segments) for t in self.tokens),
                " ".join("-".join(row) for row in gloss), self.translation(locale))

    def to_dict(self) -> dict[str, object]:
        return {
            "language_key": self.language_key, "frame_key": self.frame_key, "year": self.year,
            "stage_id": self.stage_id, "tokens": [token.to_dict() for token in self.tokens],
            "translation_key": self.translation_key, "translation_params": dict(self.translation_params),
            "surface": self.surface,
        }

    @classmethod
    def from_dict(cls, data: object) -> GlossedUtterance:
        fields = mapping(data, "utterance")
        year = fields.get("year")
        tokens = tuple(GlossedToken.from_dict(t) for t in collection(fields.get("tokens"), "tokens"))
        if type(year) is not int or not tokens:
            raise ValueError("Invalid utterance date or tokens")
        result = cls(
            language_key=require_key(fields.get("language_key"), "language_key"),
            frame_key=require_key(fields.get("frame_key"), "frame_key"),
            year=year, tokens=tokens,
            translation_key=require_key(fields.get("translation_key"), "translation_key"),
            stage_id=require_key(fields.get("stage_id"), "stage_id"),
            translation_params=strings(fields.get("translation_params", {}), "translation_params"),
        )
        if fields.get("surface") != result.surface:
            raise ValueError("Reading differs from inscription")
        return result
