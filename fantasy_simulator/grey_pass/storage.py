"""Separate format; no interaction with the simulator's v9 saves.

This small deterministic scenario has a bounded number of decisions. Replay the
orders using the stored historical words and require exact agreement with the
saved snapshot, including pending work, itinerary, consent, holdings and memories.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .game import act, new_game
from .model import WINTER, GreyPass, Texts

MAX_BYTES = 1_048_576


def _encode(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field")
    return fields


def from_dict(data: dict) -> GreyPass:
    try:
        if data.get("format") != "grey-pass/1":
            raise ValueError("Not a Grey Pass record")
        commands = data["commands"]
        if not isinstance(commands, list) or len(commands) > WINTER:
            raise ValueError("Too many orders")
        campaign = new_game(Texts.from_dict(data["texts"]))
        for order in commands:
            if not isinstance(order, str):
                raise ValueError("Invalid order")
            act(campaign, order)
        if _encode(campaign.to_dict()) != _encode(data):
            raise ValueError("The orders disagree with this snapshot")
        return campaign
    except (KeyError, IndexError, AttributeError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError("Malformed Grey Pass record") from exc


def load(path: Path) -> GreyPass:
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversize Grey Pass record")
    try:
        return from_dict(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique))
    except RecursionError as exc:
        raise ValueError("Excessive nesting") from exc


def save(state: GreyPass, path: Path) -> None:
    if path.is_symlink():
        raise ValueError("Not writing through a symbolic link")
    if path.exists():
        # A typographical error must not replace a world save or another document.
        load(path)
    data = state.to_dict()
    from_dict(data)
    payload = _encode(data).encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise ValueError("Oversize Grey Pass record")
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
