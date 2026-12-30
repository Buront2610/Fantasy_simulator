"""A clay tablet belongs to one source event. Its find spot is not necessarily the scene."""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any


def _label(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty tablet text")
    return value


@dataclass(frozen=True)
class Tablet:
    """An immutable original, addressed by (source record id, repository site id).

    Keep the surface and proper names, not a live pointer to a mutable actor or
    place. The language history supplies the interlinear analysis at stage_id.
    """

    site_id: str
    culture_key: str
    language_key: str
    frame_key: str
    stage_id: str
    surface: str
    place_name: str
    names: tuple[tuple[str, str], ...]
    seal: str
    # Only roots still in older local use. Each number limits replacements,
    # not phonology or the date of the sentence.
    retained: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        for field in fields(self):
            if field.name not in ("names", "retained"):
                _label(getattr(self, field.name))
        if not isinstance(self.names, tuple) or not self.names:
            raise ValueError("Missing tablet names")
        for pair in self.names:
            if not isinstance(pair, tuple) or len(pair) != 2:
                raise ValueError("Invalid tablet name")
            _label(pair[0])
            _label(pair[1])
        if self.names != tuple(sorted(dict(self.names).items())):
            raise ValueError("Invalid or duplicate tablet names")
        stage = self.stage_id.split(":")
        if len(stage) != 3 or not stage[1].isascii() or not stage[1].isdigit():
            raise ValueError("Invalid tablet stage")
        self._check_local_words()

    def _check_local_words(self) -> None:
        if not isinstance(self.retained, tuple):
            raise ValueError("Invalid local vocabulary")
        last = ""
        for pair in self.retained:
            if (not isinstance(pair, tuple) or len(pair) != 2 or _label(pair[0]) <= last
                    or type(pair[1]) is not int or not 0 <= pair[1] < self.cursor):
                raise ValueError("Invalid local vocabulary")
            last = pair[0]

    @property
    def cursor(self) -> int:
        return int(self.stage_id.split(":")[1])

    def to_dict(self) -> dict[str, Any]:
        data = {**vars(self), "names": dict(self.names)}
        if self.retained:
            data["retained"] = dict(self.retained)
        else:
            del data["retained"]
        return data

    @classmethod
    def from_dict(cls, data: object) -> Tablet:
        if not isinstance(data, dict) or data.keys() | {"retained"} != {field.name for field in fields(cls)}:
            raise ValueError("Invalid tablet fields")
        retained = data.get("retained", {})
        if not isinstance(retained, dict) or ("retained" in data and not retained):
            raise ValueError("Invalid local vocabulary")
        limits = sorted((_label(k), v) for k, v in retained.items())
        names = data["names"]
        if not isinstance(names, dict):
            raise ValueError("Invalid tablet names")
        pairs = sorted((_label(k), _label(v)) for k, v in names.items())
        return cls(**{**data, "names": tuple(pairs), "retained": tuple(limits)})


def check_tablets(items: tuple[Tablet, ...]) -> None:
    if not isinstance(items, tuple) or any(not isinstance(item, Tablet) for item in items):
        raise ValueError("Invalid event tablets")
    if len({item.site_id for item in items}) != len(items):
        raise ValueError("Duplicate tablet for one event and site")


def load_tablets(payload: object) -> tuple[Tablet, ...]:
    if not isinstance(payload, list):
        raise ValueError("Invalid event tablets")
    return tuple(Tablet.from_dict(item) for item in payload)
