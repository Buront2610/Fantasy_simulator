"""Keep a player's local reading, any transfer and the day it costs inseparable."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import fields
from typing import TYPE_CHECKING, Any

from .adventure_transaction import restore_rng, snapshot_rng

if TYPE_CHECKING:
    from .engine import Simulator


@contextmanager
def study_day(sim: Simulator) -> Iterator[None]:
    """Only explicit local study commits an entire day. No checkpoint on ordinary ticks or previews."""
    world = sim.world
    # Health, a second expedition, seasonal changes and even a year end can fall on this day.
    # Keep live objects that callers hold and copy their attributes together, preserving shared references.
    live: list[Any] = [sim, world, world.assets, *world.characters, *world.active_adventures]
    terrain: list[Any] = [*world.grid.values(), *world.routes]
    generators = [(rng, snapshot_rng(rng)) for rng in (sim.rng, sim.id_rng)]
    memo = {id(item): item for item in (*live, *terrain, sim.rng, sim.id_rng, world._setting_bundle)}
    # As in WorldEventRecorderPort, existing reports are never edited by progression.
    # Snapshot the ordered collection, including reports a month end might prune.
    memo.update((id(row), row) for row in world.event_records)
    objects = deepcopy([vars(obj) for obj in live], memo)
    places = deepcopy([{f.name: getattr(obj, f.name) for f in fields(obj)} for obj in terrain], memo)
    try:
        yield
        if sim.advance_until_decision(1) != 1:
            raise ValueError("A reading must use exactly one day")
    except BaseException:
        for obj, state in zip(live, objects, strict=True):
            vars(obj).clear()
            vars(obj).update(state)
        for obj, state in zip(terrain, places, strict=True):
            for name, value in state.items():
                setattr(obj, name, value)
        for rng, snapshot in generators:
            restore_rng(rng, snapshot)
        world._event_index.reset(world.event_records)
        raise
