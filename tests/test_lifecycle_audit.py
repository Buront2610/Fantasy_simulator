"""User-facing lifecycle demo and observation hooks."""

import json
from pathlib import Path

from fantasy_simulator.events import EventResult
from fantasy_simulator.persistence.save_load import load_simulation
from scripts.lifecycle_audit import _build, audit


def test_observer_preserves_records_needed_to_link_injury_to_adventure():
    sim = _build(33, 80)
    actor = sim.world.characters[0]
    for kind in ("battle", "condition_worsened"):
        result = EventResult("test", [actor.char_id], event_type=kind, year=sim.world.year)
        record = sim._record_event(result, actor.location_id)
        assert record is sim.world.event_records[-1]
        assert record.primary_actor_id == actor.char_id
    assert sim.counts["battle"] == 1


def test_demo_save_can_be_opened_by_the_game(tmp_path: Path):
    path = tmp_path / "starter.json"
    report = audit(14, years=1, save=path)
    assert report["lifecycle_round_trip"] is True
    assert not report["below_maturity"]
    assert report["health"]["alive"] > 0
    assert report["participants"]
    sim = load_simulation(str(path))
    assert sim.world.year == 1001
    assert sim.world.setting_bundle.world_definition.lifecycle_reference_lifespan_years == 80
    definition = json.loads(path.read_text(encoding="utf-8"))["world"]["setting_bundle"]["world_definition"]
    assert definition["lifecycle_reference_lifespan_years"] == 80
