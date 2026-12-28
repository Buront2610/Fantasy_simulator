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

    def __post_init__(self) -> None:
        for field in fields(self):
            if field.name != "names":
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

    @property
    def cursor(self) -> int:
        return int(self.stage_id.split(":")[1])

    def to_dict(self) -> dict[str, Any]:
        return {**vars(self), "names": dict(self.names)}

    @classmethod
    def from_dict(cls, data: object) -> Tablet:
        if not isinstance(data, dict) or data.keys() != {field.name for field in fields(cls)}:
            raise ValueError("Invalid tablet fields")
        names = data["names"]
        if not isinstance(names, dict):
            raise ValueError("Invalid tablet names")
        pairs = sorted((_label(k), _label(v)) for k, v in names.items())
        return cls(**{**data, "names": tuple(pairs)})


def check_tablets(items: tuple[Tablet, ...]) -> None:
    if not isinstance(items, tuple) or any(not isinstance(item, Tablet) for item in items):
        raise ValueError("Invalid event tablets")
    if len({item.site_id for item in items}) != len(items):
        raise ValueError("Duplicate tablet for one event and site")


def load_tablets(payload: object) -> tuple[Tablet, ...]:
    if not isinstance(payload, list):
        raise ValueError("Invalid event tablets")
    return tuple(Tablet.from_dict(item) for item in payload)
