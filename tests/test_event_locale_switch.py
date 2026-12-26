"""A stored fact must be readable in either locale without altering the fact."""

from copy import deepcopy

import pytest

from fantasy_simulator.i18n import tr, tr_term, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.archive_visits import archive_visits, consult_copy
from fantasy_simulator.simulation.crossroads import new_crossroads
from fantasy_simulator.simulation.population import migration_summary, run_population_maintenance
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.world_event.rendering import render_event_record
from tests.test_adventure_decisions import _ctx


def check_record(record, original, second):
    before = deepcopy(record.to_dict())
    assert record.summary_key
    assert render_event_record(record, original, strict=True) == record.description
    translated = render_event_record(record, second, strict=True)
    assert translated != record.description
    assert record.to_dict() == before
    return translated


@pytest.mark.parametrize("source,second", [("en", "ja"), ("ja", "en")])
def test_recovery_migration_and_departure_localize_after_reload(monkeypatch, source, second):
    with use_locale(source):
        sim = Simulator(_build_default_world(6, seed=7), seed=2)
        actors = sim.world.characters
        actors[0].injury_status = "serious"
        with monkeypatch.context() as patch:
            patch.setattr(sim.rng, "random", lambda: 0)
            sim._recover_injuries()
            sim._recover_injuries()
        assert actors[0].injury_status == "none"
        groups = [actors[:1], actors[:2]]
        for group in groups:
            monkeypatch.setattr("fantasy_simulator.simulation.population.add_migrant_adventurers",
                                lambda *args, **kwargs: group)
            run_population_maintenance(sim)
            assert sim.world.event_records[-1].description == migration_summary(group, sim.world)
        actors[1].location_id = actors[0].location_id
        sim._start_party_adventure(actors[:2])
        sim._start_solo_adventure(actors[2:])
        restored = Simulator.from_dict(sim.to_dict())
    with use_locale(second):
        translated = {r.summary_key: check_record(r, source, second) for r in restored.world.event_records
                      if r.kind in {"injury_recovery", "immigration", "adventure_started"}}
        assert len(translated) == 6
        assert tr("injury_status_injured") in translated["events.condition_improved.summary"]
        assert tr_term(actors[0].job) in translated["events.population_migrant_arrived.summary"]
        assert tr_term(actors[0].race) in translated["events.population_migrant_arrived.summary"]
        assert "events.party_set_out.summary" in translated and "events.adventure_set_out.summary" in translated


def test_cargo_repair_and_archive_names_localize_without_rewriting_the_receipts():
    with use_locale("ja"):
        sim = new_crossroads()
        play_opening(sim, _ctx("1", "4"))
        visit = next(v for v in archive_visits(sim) if v.student_id == "mira" and "old" in v.words)
        consult_copy(sim, visit, "old")
        restored = Simulator.from_dict(sim.to_dict())
    translated = {r.summary_key: check_record(r, "ja", "en") for r in restored.world.event_records
                  if r.kind in {"adventure_started", "adventure_cargo_delivered"}}
    with use_locale("en"):
        for key in ("events.cargo_departure.summary", "events.adventure_cargo_delivered.summary"):
            assert tr("assets.kind_monster_trophy") in translated[key]
    # Names are historical data, including names entered or generated in Japanese.
    assert sim.world.get_character_by_id("tess").name in translated["events.study_departure.summary"]
    assert sim.world.get_character_by_id("mira").name in translated["events.repair_departure.summary"]


def test_legacy_departure_without_a_key_still_renders_as_written():
    payload = new_crossroads().to_dict()
    departure = next(r for r in payload["world"]["event_records"] if r["kind"] == "adventure_started")
    departure.pop("summary_key")
    departure["render_params"] = {"asset_operations": departure["render_params"]["asset_operations"]}
    restored = Simulator.from_dict(payload)
    event = restored.world.get_event_by_id(departure["record_id"])
    assert render_event_record(event, "ja", strict=True) == departure["description"]
    assert render_event_record(event, "en", strict=True) == departure["description"]
