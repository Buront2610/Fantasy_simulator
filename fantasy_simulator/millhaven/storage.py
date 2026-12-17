"""Isolated millhaven/1 save files. Rebuild the four decisions and compare records."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..language.grammar_schema import collection, mapping, require_key
from .evidence import HistoricalTexts
from .game import act, delegate, new_game
from .model import FIRST_YEAR, FRUIT, RULE_VERSION, Millhaven

MAX_BYTES = 65_536


def _encode(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _unique(items: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate field")
    return result


def _replay_autumns(state: Millhaven, fields: dict[str, object]) -> Millhaven:
    rows = collection(fields["pressings"], "pressings")
    if len(rows) > len(FRUIT):
        raise ValueError("Too many harvests")
    delegation = fields["delegation"]
    first = len(rows)
    if delegation is not None:
        start = mapping(delegation, "delegation")["first_autumn"]
        if type(start) is not int or not 1 <= start <= len(FRUIT) or len(rows) != len(FRUIT):
            raise ValueError("Delegation must end after the third autumn")
        first = start - 1
    for row in rows[:first]:
        state = act(state, require_key(mapping(row, "harvest")["order"], "order"))
    return delegate(state) if delegation is not None else state


def from_dict(data: object) -> Millhaven:
    try:
        fields = mapping(data, "Millhaven save")
        if fields.get("format") != "millhaven/1" or fields.get("rule_version") != RULE_VERSION:
            raise ValueError("Not a supported Millhaven record")
        state = _replay_autumns(new_game(HistoricalTexts.from_dict(fields["texts"], FIRST_YEAR)), fields)
        if fields["festival"] is not None:
            row = mapping(fields["festival"], "festival")
            state = act(state, require_key(row["order"], "festival order"))
        if _encode(state.to_dict()) != _encode(data):
            raise ValueError("The choices disagree with the saved records")
        return state
    except (KeyError, AttributeError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("Malformed Millhaven record") from exc


def load(path: Path) -> Millhaven:
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Millhaven record exceeds its size limit")
    try:
        return from_dict(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique))
    except RecursionError as exc:
        raise ValueError("Excessive nesting") from exc


def save(state: Millhaven, path: Path) -> None:
    if path.is_symlink():
        raise ValueError("Cannot replace a symbolic link")
    if path.exists():
        load(path)  # Never replace a different game or an unrelated document.
    snapshot = state.to_dict()
    from_dict(snapshot)
    payload = _encode(snapshot).encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise ValueError("Millhaven record exceeds its size limit")
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
