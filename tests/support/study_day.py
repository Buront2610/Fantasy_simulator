"""Check that the same offer is usable after a failed day's reading."""

from copy import deepcopy

import pytest

from fantasy_simulator.simulation import Simulator


FAILURES = ["_record_world_event", "_run_adventure_phase", "advance_until_decision"]


def verify_reading_retry(sim, action, method, monkeypatch):
    world = sim.world
    actors = list(world.characters)
    parties = list(world.active_adventures)
    places = list(world.grid.values())
    roads = list(world.routes)
    ledger, rng, id_rng = world.assets, sim.rng, sim.id_rng
    original = deepcopy(sim.to_dict())
    clean = Simulator.from_dict(deepcopy(original))
    action(clean)
    step = getattr(sim, method)

    def fault(*args, **kwargs):
        step(*args, **kwargs)
        raise RuntimeError("reading interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(sim, method, fault)
        with pytest.raises(RuntimeError, match="reading interrupted"):
            action(sim)
    assert sim.to_dict() == original
    assert world is sim.world and ledger is world.assets and (rng, id_rng) == (sim.rng, sim.id_rng)
    assert all(world.get_character_by_id(a.char_id) is a for a in actors)
    assert all(world.get_adventure_by_id(a.adventure_id) is a for a in parties)
    assert all(world.get_location_by_id(site.id) is site for site in places)
    assert all(before is after for before, after in zip(roads, world.routes, strict=True))
    assert all(world.get_event_by_id(row.record_id) is row for row in world.event_records)
    assert Simulator.from_dict(sim.to_dict()).to_dict() == original
    action(sim)
    assert sim.to_dict() == clean.to_dict()
