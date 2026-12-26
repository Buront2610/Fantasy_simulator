"""The consequences of a road contract outlive the chronological adventure list."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.crossroads import new_crossroads
from fantasy_simulator.ui.inscription_presenter import repair_history_lines
from fantasy_simulator.ui.screen_cargo import request_cargo_transport
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.world_history.repairs import first_crossings, repair_history
from fantasy_simulator.world_history.retention import compact_world_history, protected_event_ids
from tests.test_adventure_cargo import cargo_world, finish  # noqa: F401
from tests.test_adventure_decisions import _ctx
from tests.test_road_repair import closure, send  # noqa: F401


@pytest.mark.parametrize("road,other,locale", [("1", "tess", "ja"), ("2", "ivo", "en")])
def test_first_crossing_and_decision_survive_expiry_of_the_shipment(road, other, locale):
    with use_locale(locale):
        sim = new_crossroads()
        world = sim.world
        play_opening(sim, _ctx(road, "4"))
        row, = repair_history(world)
        assert row.first_crossing.primary_actor_id == other
        assert row.decision.render_params["delegated"]
        assert row.status == "open" and row.reopening.record_id == row.loans[0].cause_event_id
        assert row.work.record_id in row.reopening.cause_event_ids
        # Drop the expedition and evict both recent location references and optional events.
        for location in world.grid.values():
            location.recent_event_ids.clear()
        compact_world_history(world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
        assert not world.completed_adventures
        assert {row.decision.record_id, row.first_crossing.record_id} <= protected_event_ids(world)
        sim = Simulator.from_dict(sim.to_dict())
        before = deepcopy(sim.to_dict())
        result = FantasyAppService(sim).handle_command({"command": "get_road_history"})
        answer, = result.data["repairs"]
        assert answer == repair_history(sim.world)[0].to_dict()
        assert answer["first_crossing"]["record_id"] == row.first_crossing.record_id
        assert answer["decision"]["record_id"] == row.decision.record_id
        answer["loans"][0]["payload"].clear()
        answer["work"]["render_params"].clear()
        ctx = _ctx("")
        assert not request_cargo_transport(sim, ctx)
        assert tr("repair.status_open") in ctx.out.text
        assert row.loans[0].payload["source_form"] in ctx.out.text
        assert sim.to_dict() == before


def test_later_reopening_does_not_erase_or_prolong_a_previous_benefit():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "1"))
    original, = repair_history(sim.world)
    for blocked, expected in ((True, "blocked"), (False, "reopened")):
        sim.world.apply_route_blocked_change("route_002", blocked, recording=sim._world_change_recording())
        record, = repair_history(sim.world)
        assert record.status == expected
        assert record.first_crossing.record_id == original.first_crossing.record_id
        assert record.loans == original.loans
        assert tr(f"repair.status_{expected}") in repair_history_lines(sim.world, record)[0]
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


def test_keep_one_independent_witness_per_opening_and_require_a_causal_link():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "2"))
    row, = repair_history(sim.world)
    first = row.first_crossing
    repeats = [replace(first, record_id=f"later-{i}") for i in range(30)]
    unrelated = replace(first, record_id="unrelated", cause_event_ids=[])
    builder = replace(first, record_id="builder", primary_actor_id=row.work.primary_actor_id)
    assert first_crossings([builder, unrelated, first, *repeats]) == {row.reopening.record_id: first}


def test_builder_going_home_is_not_a_benefit_to_another_party(closure):  # noqa: F811
    sim, hero, order = closure
    assert repair_history(sim.world) == []
    finish(sim, send(sim, hero, order))
    row, = repair_history(sim.world)
    assert row.first_crossing is None and row.loans == ()
    assert tr("repair.unconfirmed") in repair_history_lines(sim.world, row)
