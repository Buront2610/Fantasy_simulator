"""User-facing lifecycle demo and observation hooks."""

import json
from pathlib import Path

from fantasy_simulator.persistence.save_load import load_simulation
from scripts.lifecycle_audit import audit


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
