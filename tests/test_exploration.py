"""A player can order a finite, observable search on day one of an ordinary campaign."""

from copy import deepcopy
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.adventure.policy import AdventurePolicyEngine
from fantasy_simulator.adventure.rewards import find_discovery, search_targets
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.assets.ledger import AssetLedger
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.exploration import exploration_leaders, exploration_options, start_exploration
from fantasy_simulator.simulation.inscription_studies import study_inscription, study_options
from fantasy_simulator.simulation.transport_plans import cargo_options
from fantasy_simulator.simulation.watch import advance_until_watch, tracked_journeys
from fantasy_simulator.ui.screen_adventures import prompt_adventure_option
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.ui.screen_watch import show_watch, watch_lines
from tests.test_adventure_decisions import _ctx


@pytest.fixture
def sim():
    return Simulator(_build_default_world(12, 1), seed=1001, world_changes_per_year=1)


def _first(sim):
    return exploration_options(sim, exploration_leaders(sim)[0].char_id)[0]


@pytest.mark.parametrize("target", ["moon_silver", "lore_fragment"])
def test_first_expedition_budget_and_follow_up_survive_save_at_decision_and_return(sim, tmp_path, target):
    before = deepcopy(sim.to_dict())
    plan = _first(sim)
    assert plan.destination == "loc_the_grey_pass" and plan.proficiency == 90
    assert sim.to_dict() == before
    run = start_exploration(sim, plan, target)
    assert tracked_journeys(sim) == [run]
    assert not sim.world.assets.seeded_sites
    assert plan.travel.budget == run.schedule.provisions
    report = advance_until_watch(sim, 100)
    assert "decision" in report["reasons"] and report["days_advanced"] == plan.travel.outbound + 1
    entry, = report["choices"]
    assert entry["sought_asset"] == target
    assert entry["option_estimates"]["proceed_cautiously"] == asdict(plan.cautious)
    assert entry["option_estimates"]["press_on"] == asdict(plan.swift)
    assert not exploration_leaders(sim)

    path = str(tmp_path / "journey.json")
    assert save_simulation(sim, path)
    other = load_simulation(path)
    assert other is not None and other.to_dict() == sim.to_dict()
    for s in (sim, other):
        assert s.resolve_adventure_choice(run.adventure_id, "proceed_cautiously")
        assert advance_until_watch(s, 100)["days_advanced"] == 1 + plan.cautious.days
        active = s.world.get_adventure_by_id(run.adventure_id)
        assert active.schedule.provisions == plan.cautious.remaining
        assert active.state == "returning" and active.pending_choice is None
        assert tr("search.bringing") in " ".join(watch_lines(s))
        assert advance_until_watch(s, 100)["days_advanced"] == plan.travel.returning
        assert active.is_resolved and active.objective.status == "completed"
    assert sim.to_dict() == other.to_dict()
    assert save_simulation(sim, path)
    sim = load_simulation(path)
    assert sim is not None and sim.to_dict() == other.to_dict()
    if target == "moon_silver":
        actor = sim.world.get_character_by_id(plan.leader_id)
        owner = AssetRef("character", actor.char_id)
        assert sim.world.assets.stocks[("moon_silver", owner, owner)] == 10
        assert any(person is actor and kind == target and amount >= 3 for person, kind, _, amount in
                   cargo_options(sim.world))
        assert tr("cargo.menu") in " ".join(watch_lines(sim))
        ship = sim.start_cargo_transport(actor.char_id, plan.destination, target, 3, source_kind="character")
        assert ship.objective.cargo.state == "in_transit"
        assert sim.world.assets.stocks[(target, owner, owner)] == 10
        sim.advance_days(60)
        assert ship.objective.cargo.state == "delivered"
        assert sim.world.assets.stocks[(target, owner, owner)] == 7
        assert sim.world.assets.stocks[(target, owner, AssetRef("site", plan.destination))] == 3
    else:
        assert tr("study.menu") in " ".join(watch_lines(sim))
        source = next(o for o in study_options(sim) if o.reader_id == plan.leader_id)
        assert source.reading.words == {"old", "gate", "close", "guard"}
        assert "lore_fragment" not in search_targets(sim.world.assets, plan.destination)
        original = sim.world.assets.artifacts[source.artifact_id]
        note = study_inscription(sim, source)
        assert note.render_params["artifact_id"] == original.artifact_id
        assert sim.world.assets.artifacts[source.artifact_id] == original
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


@pytest.mark.parametrize("change", ["day", "injury", "move", "age", "stopped", "cost", "unknown"])
def test_stale_plan_or_ineligible_leader_never_consumes_a_draw_or_creates_a_cache(sim, change):
    plan = _first(sim)
    leader = sim.world.get_character_by_id(plan.leader_id)
    if change == "day":
        sim.advance_days(1)
    elif change == "injury":
        leader.injury_status = "injured"
    elif change == "move":
        leader.location_id = plan.destination
    elif change == "age":
        leader.age = 2
    elif change == "stopped":
        sim.adventure_steps_per_year = 0
    elif change == "cost":
        plan = replace(plan, travel=plan.travel._replace(budget=1))
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="exploration plan"):
        start_exploration(sim, plan, "ancient_relic" if change == "unknown" else "moon_silver")
    assert before == sim.to_dict()


def test_depletion_between_departure_and_work_uses_neither_substitution_nor_a_duplicate(sim, monkeypatch):
    monkeypatch.setattr(AdventurePolicyEngine, "compute_injury_chance", lambda *_: 0)
    monkeypatch.setattr(AdventurePolicyEngine, "compute_loot_chance", lambda *_: 1)
    monkeypatch.setattr("fantasy_simulator.adventure.state_machine.hazard_threshold", lambda _: 0)
    one, two = exploration_leaders(sim)[:2]
    two.location_id = one.location_id
    for actor in (one, two):
        plan = next(p for p in exploration_options(sim, actor.char_id) if p.destination == "loc_the_grey_pass")
        start_exploration(sim, plan, "lore_fragment")
    first, second = tracked_journeys(sim)
    sim.advance_until_decision(60)
    assert sim.resolve_adventure_choice(first.adventure_id, "press_on")
    assert sim.resolve_adventure_choice(second.adventure_id, "proceed_cautiously")
    sim.advance_days(100)
    assert first.objective.status == "completed" and second.objective.status == "invalidated"
    assert second.objective.reason == "depleted" and second.loot_summary == []
    assert search_targets(sim.world.assets, plan.destination) == ("moon_silver",)
    item = sim.world.assets.artifacts[f"artifact:{plan.destination}:lore"]
    assert item.custodian == item.owner == AssetRef("character", one.char_id)
    assert len(item.history) == 2
    assert len(sim.world.get_events_by_kind("adventure_discovery")) == 1
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


def test_private_stock_and_document_at_same_site_never_become_a_public_target():
    assets = AssetLedger()
    assets.seed_site("mountain")
    site, owner = AssetRef("site", "mountain"), AssetRef("character", "a")
    assets.transfer_stock("moon_silver", site, site, owner, site, 20, operation_id="private", tick=1)
    key = "artifact:mountain:lore"
    assets.move_artifact(key, owner, site, operation_id="private-note", tick=1, reason="discovered")
    assert search_targets(assets, "mountain") == ()
    before = deepcopy(assets.to_dict())
    for target in ("moon_silver", "lore_fragment"):
        run = SimpleNamespace(destination="mountain", objective=AdventureObjective(sought_asset=target),
                              loot_summary=[])
        assert find_discovery(SimpleNamespace(assets=assets), run, [], None) is None
    assert before == assets.to_dict()


@pytest.mark.parametrize("value", ["moon_silver", "ancient_relic", "", True, None, []])
def test_departure_witness_prevents_target_substitution_on_reload(sim, value):
    start_exploration(sim, _first(sim), "lore_fragment")
    data = sim.to_dict()
    data["world"]["active_adventures"][0]["objective"]["sought_asset"] = value
    with pytest.raises(ValueError, match="[Ee]xploration"):
        Simulator.from_dict(data)


def test_removing_both_goal_and_departure_reference_does_not_turn_request_into_auto_exploration(sim):
    run = start_exploration(sim, _first(sim), "lore_fragment")
    run.objective.sought_asset = None
    run.related_event_ids.clear()
    with pytest.raises(ValueError, match="exploration"):
        sim.to_dict()


def test_commit_failure_rolls_back_leader_id_and_journal(sim, monkeypatch):
    plan = _first(sim)
    before = deepcopy(sim.to_dict())

    def fail(*args, **kwargs):
        raise RuntimeError("journal full")

    monkeypatch.setattr(sim, "_record_world_event", fail)
    with pytest.raises(RuntimeError, match="journal full"):
        start_exploration(sim, plan, "moon_silver")
    assert before == sim.to_dict()
    assert _first(sim) == plan


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_cli_preview_cancel_then_dispatch_and_review_actual_odds(sim, locale):
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        for answers in [("7", ""), ("7", "1", ""), ("7", "1", "1", "")]:
            assert not show_watch(sim, _ctx(*answers))
            assert sim.to_dict() == before
        ctx = _ctx("7", "1", "1", "2")
        assert show_watch(sim, ctx)
        assert "85.3%" in ctx.out.text and "69.8%" in ctx.out.text and "search." not in ctx.out.text
        run, = tracked_journeys(sim)
        assert run.objective.sought_asset == "lore_fragment"
        assert show_watch(sim, _ctx("1"))
        item, = sim.get_pending_adventure_choices()
        ctx = _ctx("2")
        assert prompt_adventure_option(sim, item, ctx)
        assert tr("assets.kind_lore_fragment") in ctx.out.text and "85.3%" in ctx.out.text
        assert "search." not in ctx.out.text
        assert show_watch(sim, _ctx("1")) and show_watch(sim, _ctx("1"))
        assert run.objective.status == "completed"


def test_headless_order_requires_the_actual_forecast_and_matches_the_cli(sim):
    service = FantasyAppService(sim)
    first = {"command": "get_exploration_options"}
    leader = service.handle_command(first).data["leaders"][0]
    plan = service.handle_command({**first, "leader_id": leader["leader_id"]}).data["plans"][0]
    order = {"command": "start_exploration", "plan": plan, "target": "moon_silver"}
    before = deepcopy(sim.to_dict())
    for bad in [{**order, "target": "ancient_relic"}, {**order, "unknown": "x"},
                {**order, "plan": {**plan, "elapsed_days": False}}]:
        with pytest.raises(ValueError):
            service.handle_command(bad)
    assert before == sim.to_dict()
    result = service.handle_command(order)
    assert result.data["adventure_id"] == tracked_journeys(sim)[0].adventure_id
    cli = Simulator.from_dict(deepcopy(before))
    assert show_watch(cli, _ctx("7", "1", "1", "1"))
    assert cli.to_dict() == sim.to_dict()
    with pytest.raises(ValueError):
        service.handle_command(order)
