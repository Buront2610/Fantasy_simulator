"""What the party promises to try, what it consumes and what it records."""

from copy import deepcopy

import pytest

from fantasy_simulator.adventure import AdventureChoice, AdventureRun
from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.i18n import tr
from fantasy_simulator.i18n.engine import use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_adventures import _option_estimate_text, _resolve_pending_adventure_choice
from fantasy_simulator.world_event.rendering import render_event_record
from tests.test_adventure_cargo import cargo_world, depart  # noqa: F401
from tests.test_adventure_decisions import _ctx
from tests.test_adventure_routes import advance_due
from tests.test_adventure_schedule import simulation, waiting  # noqa: F401


@pytest.mark.parametrize("option, days", [("press_on", 8), ("proceed_cautiously", 15), ("retreat", 10)])
def test_current_choice_cost_matches_resolution_and_leaves_rng_untouched(simulation, option, days):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    before = deepcopy(sim.to_dict())
    options = FantasyAppService(sim).handle_command({"command": "get_pending_choices"}).data["choices"]
    item, = options
    assert item["default_reason_key"] == "policy_cautious"
    estimate = item["option_estimates"][option]
    assert (estimate["days"], estimate["person_days"], estimate["remaining"]) == (days, days, 60 - days)
    assert estimate["limit"] is None
    assert sim.to_dict() == before
    assert sim.resolve_adventure_choice(run.adventure_id, option)
    assert run.schedule.next_step_tick == sim.elapsed_days + 1 + days
    assert run.schedule.remaining_provisions(run.schedule.next_step_tick, 1) == estimate["remaining"]
    if option != "retreat":
        risk = run._compute_injury_chance(sim.world.characters)
        assert estimate["hazard_percent"] == round(100 * min(0.60, risk * (0.24 / 0.18)), 1)
    else:
        assert estimate["hazard_percent"] is None
    assert not sim.world.event_records[-1].render_params.get("delegated")


def test_forecast_counts_both_bands_of_the_single_encounter_roll(simulation, monkeypatch):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    monkeypatch.setattr("fantasy_simulator.adventure.policy.AdventurePolicyEngine.compute_injury_chance",
                        lambda *_: 0.18)
    estimates = sim.get_pending_adventure_choices()[0]["option_estimates"]
    assert estimates["press_on"]["hazard_percent"] == 24.0


@pytest.mark.parametrize("limit", ["deadline", "supplies"])
def test_slower_choice_would_exhaust_the_remaining_window(simulation, limit):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    if limit == "deadline":
        run.schedule.deadline_tick = 11
    else:
        run.schedule.provisions = 10
    costs = sim.get_pending_adventure_choices()[0]["option_estimates"]
    assert costs["press_on"]["limit"] is None
    cautious = costs["proceed_cautiously"]
    assert cautious["limit"] == limit and cautious["hazard_percent"] is None
    assert tr(f"choice.blocked_{limit}") in _option_estimate_text(cautious)
    assert sim.resolve_adventure_choice(run.adventure_id)
    advance_due(sim, run)
    assert sim.world.event_records[-1].render_params["limit"] == limit


@pytest.mark.parametrize("via_app", [False, True])
def test_delegation_records_the_saved_reason_and_renders_in_both_locales(simulation, via_app):  # noqa: F811
    sim, run, hero = simulation
    waiting(run)
    run.objective = AdventureObjective(pace="cautious")
    with use_locale("ja"):
        if via_app:
            FantasyAppService(sim).handle_command({"command": "delegate_choice", "adventure_id": run.adventure_id})
        else:
            ctx = _ctx("1", "4")
            assert _resolve_pending_adventure_choice(sim, ctx)
            assert tr("choice.basis_cautious") in ctx.out.text
            action = tr("choice.action_work")
            assert tr("choice.estimate", action=action, days=15, cost=15, remaining=45) in ctx.out.text
    restored = Simulator.from_dict(sim.to_dict())
    record = restored.world.event_records[-1]
    params = record.render_params
    assert record.kind == "adventure_choice" and params["delegated"] is True
    assert params["default_option"] == params["selected_option"] == "proceed_cautiously"
    assert params["reason_key"] == "choice.basis_cautious"
    for lang in ("ja", "en"):
        with use_locale(lang):
            line = render_event_record(record, locale=lang, strict=True)
            assert hero.name in line and tr("choice.basis_cautious") in line
            assert tr("choice_proceed_cautiously") in line and "proceed_cautiously" not in line


def test_older_default_does_not_invent_a_rationale(simulation):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    run.pending_choice.default_option = "retreat"
    assert sim.get_pending_adventure_choices()[0]["default_reason_key"] == "choice.basis_saved"
    assert sim.resolve_adventure_choice(run.adventure_id)
    assert sim.world.event_records[-1].render_params["reason_key"] == "choice.basis_saved"
    assert run.state == "returning"


def test_transport_forecast_uses_task_and_route_rates_and_reports_isolation(cargo_world):  # noqa: F811
    sim, hero = cargo_world
    sim.adventure_steps_per_year = 3
    run = depart(sim, hero)
    advance_due(sim, run)
    advance_due(sim, run)
    waiting(run)
    run.pending_choice.default_option = "press_on"
    item = sim.get_pending_adventure_choices()[0]
    assert item["option_effects"]["press_on"] == tr("adventure.mission_press_on")
    assert item["option_estimates"]["press_on"]["days"] == 1
    assert item["option_estimates"]["retreat"]["days"] == 21
    sim.world.apply_route_blocked_change("wd", True, recording=sim._world_change_recording())
    estimate = sim.get_pending_adventure_choices()[0]["option_estimates"]["retreat"]
    assert estimate["days"] is None and estimate["limit"] == "route"
    assert sim.resolve_adventure_choice(run.adventure_id, "retreat")
    assert run.itinerary.waiting_for_route


@pytest.mark.parametrize("change", [
    {"default_option": "bogus"}, {"options": []}, {"options": ["press_on", "press_on"]},
    {"options": "press_on"}, {"options": {"press_on": True}}, {"selected_option": "withdraw"},
    {"context": []}, {"prompt": None},
])
def test_malformed_saved_decisions_fail_at_the_boundary(change):
    choice = AdventureChoice("order", ["press_on"], "press_on", "approach")
    with pytest.raises(ValueError):
        AdventureChoice.from_dict({**choice.to_dict(), **change})


def test_saved_wait_without_a_way_to_answer_is_rejected(simulation):  # noqa: F811
    _, run, _ = simulation
    original = run.to_dict()
    for value in (None, {}, []):
        with pytest.raises(ValueError):
            AdventureRun.from_dict(dict(original, state="waiting_for_choice", pending_choice=value))
    run.state = "waiting_for_choice"
    with pytest.raises(ValueError):
        run.to_dict()
