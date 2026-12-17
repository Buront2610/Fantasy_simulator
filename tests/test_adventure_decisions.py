"""A player may postpone, delegate or choose. Time and RNG do not advance on a retry."""

from copy import deepcopy

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.i18n import tr
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_results import _update_dirty_state_for_action
from fantasy_simulator.ui.screen_setup import screen_new_simulation
from fantasy_simulator.ui.ui_context import UIContext
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_schedule import simulation, waiting  # noqa: F401


def _ctx(*answers):
    return UIContext(inp=ScriptedInputBackend(answers=list(answers)), out=RecordingRenderBackend())


@pytest.mark.parametrize("answers", [("",), ("1", ""), ("1", "99", "x", ""), ("x", "1", "")])
def test_blank_or_retried_answer_never_delegates_or_dirties(simulation, answers):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    ctx = _ctx(*answers)
    before = deepcopy(sim.to_dict())
    assert not _update_dirty_state_for_action("resolve_pending_choice", sim, ctx)
    assert sim.to_dict() == before
    assert tr("choice_resolved") not in ctx.out.text
    if "x" in answers:
        assert tr("invalid_input") in ctx.out.text
    assert _update_dirty_state_for_action("resolve_pending_choice", sim, _ctx(""), current_dirty=True)


@pytest.mark.parametrize("answer,chosen", [("1", "press_on"), ("3", "retreat"), ("4", "proceed_cautiously")])
def test_retry_and_explicit_delegation_record_exactly_one_decision(simulation, answer, chosen):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    ctx = _ctx("x", "1", "99", answer)
    assert _update_dirty_state_for_action("resolve_pending_choice", sim, ctx)
    assert not sim.get_pending_adventure_choices()
    assert ctx.out.text.count(tr("invalid_input")) == 2
    decisions = [record for record in sim.world.event_records if record.kind == "adventure_choice"]
    assert len(decisions) == 1 and decisions[0].render_params["selected_option"] == chosen


@pytest.mark.parametrize("action", ["advance_1_day", "advance_daily_live", "advance_1_year",
                                    "advance_5_years", "advance_auto"])
def test_all_interactive_steps_stop_before_existing_decisions(simulation, action):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    before = deepcopy(sim.to_dict())
    assert not _update_dirty_state_for_action(action, sim, _ctx())
    assert sim.advance_until_decision(700) == 0
    assert sim.to_dict() == before


def test_unoffered_answer_is_rejected_at_both_boundaries(simulation):  # noqa: F811
    sim, run, hero = simulation
    waiting(run)
    before = deepcopy(sim.to_dict())
    for option in ("", "unoffered"):
        assert not sim.resolve_adventure_choice(run.adventure_id, option)
        with pytest.raises(ValueError, match="Unknown adventure choice"):
            run.resolve_choice(sim.world, hero, option=option)
    assert sim.to_dict() == before


def test_headless_decision_commands_share_the_same_pending_state(simulation):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    service = FantasyAppService(sim)
    data = service.handle_command({"command": "advance_until_decision", "max_days": 90}).to_dict()["data"]
    assert data["days_advanced"] == 0
    assert service.handle_command({"command": "get_pending_choices"}).to_dict()["data"]["choices"] == data["choices"]
    item = data["choices"][0]
    assert item["provisions"] == 60 and item["days_until_deadline"] == 60
    with pytest.raises(ValueError):
        service.handle_command({"command": "resolve_choice", "adventure_id": run.adventure_id})
    assert run.pending_choice is not None
    service.handle_command({"command": "delegate_choice", "adventure_id": run.adventure_id})
    assert sim.world.event_records[-1].render_params["selected_option"] == item["default_option"]


@pytest.mark.parametrize("window", ["", "0", "1"])
def test_cli_start_modes_and_seed_replay(monkeypatch, window):
    seen = []
    monkeypatch.setattr("fantasy_simulator.ui.screen_setup._show_results", lambda sim, ctx: seen.append(sim))
    ctx = _ctx("12", window, "1")
    screen_new_simulation(ctx)
    sim = seen[0]
    assert tr("simulation.seed_pair", people=1, timeline=1001) in ctx.out.text
    if window:
        assert sim.elapsed_days == int(window) * sim.world.days_per_year
        return
    assert 0 < sim.elapsed_days <= 20 * sim.world.days_per_year
    assert sim.get_pending_adventure_choices()
    assert not [record for record in sim.world.event_records if record.kind == "adventure_choice"]
    before = deepcopy(sim.to_dict())
    restored = Simulator.from_dict(before)
    assert restored.advance_until_decision(60) == 0
    assert restored.get_pending_adventure_choices() == sim.get_pending_adventure_choices()
    screen_new_simulation(_ctx("12", window, "1"))
    assert seen[1].elapsed_days == sim.elapsed_days
    assert seen[1].get_pending_adventure_choices() == sim.get_pending_adventure_choices()
