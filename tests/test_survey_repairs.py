"""A survey can motivate a specific repair, without spending any silver on its own."""

from copy import deepcopy
import json

import pytest

from fantasy_simulator.adventure.policy import AdventurePolicyEngine, hazard_threshold
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.crossroads import new_crossroads, opening_surveys
from fantasy_simulator.app.inscription_studies import study_inscription
from fantasy_simulator.app.transport_plans import start_survey_repair, surveyed_repairs
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character import Character
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.inscription_presenter import repair_history_lines
from fantasy_simulator.ui.combat_log_presenter import combat_log_lines_for_adventure
from fantasy_simulator.ui.screen_adventures import _cargo_manifest
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.ui.view_models import build_monthly_report_card_view
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.repairs import repair_history
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx
from tests.test_crossroads import silver


@pytest.fixture(scope="module")
def surveyed():
    sim = new_crossroads()
    assert not surveyed_repairs(sim)
    study_inscription(sim, opening_surveys(sim)[1])
    return sim.to_dict()


@pytest.fixture
def game(surveyed):
    return Simulator.from_dict(deepcopy(surveyed))


def test_authorize_the_same_trip_from_screen_or_json_and_keep_the_source_after_compaction(game, tmp_path):
    api = FantasyAppService(game)
    original = deepcopy(game.to_dict())
    studies = api.handle_command({"command": "get_inscription_studies"}).data
    offer, = studies["repairs"]
    assert offer["survey_id"] == studies["notes"][-1]["record_id"]
    assert offer["carrier_id"] == "mira" and offer["source_kind"] == "site"
    assert offer["forecast"]["quantity"] == silver(game) == 3
    assert original == game.to_dict()
    command = json.loads(json.dumps({"command": "start_survey_repair", "offer": offer}, sort_keys=True))
    order = api.handle_command(command).data
    assert order["days_advanced"] == 0 and silver(game) == 0 and not surveyed_repairs(game)
    run = game.world.get_adventure_by_id(order["adventure_id"])
    survey_id = run.objective.cargo.survey_id
    start = game.world.assets.operations[f"cargo:{run.adventure_id}:load"]["event_id"]
    assert survey_id == offer["survey_id"]
    assert [r.record_id for r in game.world.get_event_causes(start)] == [
        run.objective.cargo.repair.closure_event_id, survey_id,
    ]
    with pytest.raises(ValueError):
        api.handle_command(command)
    ui = Simulator.from_dict(original)
    assert show_studies(ui, _ctx("5", "1", "1"))
    assert ui.to_dict() == game.to_dict()
    path = str(tmp_path / "road.json")
    assert save_simulation(ui, path)
    resumed = load_simulation(path)
    game.advance_days(46)
    resumed.advance_days(46)
    assert resumed.to_dict() == game.to_dict()
    world = resumed.world
    for site in world.grid.values():
        site.recent_event_ids.clear()
    compact_world_history(world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
    loaded = Simulator.from_dict(resumed.to_dict())
    assert not loaded.world.completed_adventures
    row, = repair_history(loaded.world)
    assert row.survey.record_id == survey_id and row.first_crossing.primary_actor_id == "ivo"
    assert row.survey in loaded.world.get_event_causes(row.work.record_id)
    result = FantasyAppService(loaded).handle_command({"command": "get_road_history"})
    assert result.data["repairs"][0]["survey"] == row.survey.to_dict()
    for locale in ("ja", "en"):
        with use_locale(locale):
            lines = repair_history_lines(loaded.world, row)
            ctx = _ctx("")
            assert not show_studies(loaded, ctx)
            assert lines[0] == render_event_record(row.survey, world=loaded.world)
            assert ctx.out.text.count(lines[0]) == 1
            assert all(line in ctx.out.text for line in lines)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_no_charge_or_time_for_estimate_invalid_input_and_blank_consent(game, locale):
    with use_locale(locale):
        before = deepcopy(game.to_dict())
        for answers in (("5", ""), ("5", "1", "2", "")):
            ctx = _ctx(*answers)
            assert not show_studies(game, ctx)
            assert tr("study.repair_menu", quantity=3) in ctx.out.text
            assert "Mira" in ctx.out.text and "Eastwatch Tower" in ctx.out.text
            assert tr("study.hazard_scope") in ctx.out.text
            offer, = surveyed_repairs(game)
            for risk in offer.to_dict()["hazard_percent"].values():
                assert f"{risk:.1f}%" in ctx.out.text
            assert before == game.to_dict()


def test_offer_cannot_be_repriced_substituted_or_replayed_after_a_day(game):
    api = FantasyAppService(game)
    offer, = surveyed_repairs(game)
    original = offer.to_dict()
    forecast = original["forecast"]
    command = {"command": "start_survey_repair", "offer": original}
    before = deepcopy(game.to_dict())
    for receipt in (dict(original, survey_id="other"), dict(original, carrier_id="ivo"),
                    dict(original, forecast=dict(forecast, quantity=3.0)), dict(original, elapsed_days=True),
                    dict(original, cautious_work=dict(original["cautious_work"], handling=2.0)),
                    dict(original, cautious_work=True),
                    dict(original, resource="salt"), dict(original, hazard_percent={"uninterrupted": 0.0})):
        with pytest.raises(ValueError):
            api.handle_command(dict(command, offer=receipt))
    with pytest.raises(ValueError):
        api.handle_command(dict(command, price=0))
    assert game.to_dict() == before
    game.advance_days(1)
    assert surveyed_repairs(game)
    before = deepcopy(game.to_dict())
    with pytest.raises(ValueError):
        api.handle_command(command)
    assert game.to_dict() == before


def test_reclosing_the_same_road_requires_new_evidence(game):
    offer, = surveyed_repairs(game)
    route = offer.forecast.order.route_id
    for blocked in (False, True):
        game.world.apply_route_blocked_change(route, blocked, recording=game._world_change_recording())
        assert not surveyed_repairs(game)
    before = deepcopy(game.to_dict())
    with pytest.raises(ValueError):
        start_survey_repair(game, offer)
    assert before == game.to_dict() and silver(game) == 3


def test_departure_requires_the_specific_note_and_does_not_credit_an_unrelated_repair(game):
    offer, = surveyed_repairs(game)
    order = offer.forecast.order

    def send(**kwargs):
        return game.start_cargo_transport("mira", order.destination, "moon_silver", 3, source_kind="site", **kwargs)

    before = deepcopy(game.to_dict())
    for args in (dict(survey_id=offer.survey_id), dict(repair=order, survey_id=order.closure_event_id),
                 dict(repair=order, survey_id="missing")):
        with pytest.raises(ValueError):
            send(**args)
        assert game.to_dict() == before
    run = send(repair=order)
    assert "survey_id" not in run.objective.to_dict()["cargo"]
    game.advance_days(46)
    assert repair_history(Simulator.from_dict(game.to_dict()).world)[0].survey is None


@pytest.mark.parametrize("where", ["manifest", "start", "work"])
def test_no_substitution_after_dispatch_or_archiving(game, where):
    offer, = surveyed_repairs(game)
    run = start_survey_repair(game, offer)
    load = game.world.assets.operations[f"cargo:{run.adventure_id}:load"]
    if where == "manifest":
        payload = deepcopy(game.to_dict())
        shipment = next(a for a in payload["world"]["active_adventures"] if a["adventure_id"] == run.adventure_id)
        del shipment["objective"]["cargo"]["survey_id"]
        run.objective.cargo.survey_id = None
    else:
        game.advance_days(46)
        compact_world_history(game.world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
        assert not game.world.completed_adventures
        start = game.world.get_event_by_id(load["event_id"])
        event = start if where == "start" else repair_history(game.world)[0].work
        payload = deepcopy(game.to_dict())
        fact = next(e for e in payload["world"]["event_records"] if e["record_id"] == event.record_id)
        fact["render_params"]["survey_id"] = run.objective.cargo.repair.closure_event_id
        event.render_params["survey_id"] = run.objective.cargo.repair.closure_event_id
    with pytest.raises(ValueError):
        game.to_dict()
    with pytest.raises(ValueError):
        Simulator.from_dict(payload)


@pytest.mark.parametrize("option", [None, "press_on", "proceed_cautiously"])
def test_dispatched_carrier_matches_the_site_risk_with_or_without_a_decision(option):
    game = new_crossroads()
    study_inscription(game, opening_surveys(game)[0 if option else 1])
    offer, = surveyed_repairs(game)
    risk = offer.to_dict()["hazard_percent"]
    assert risk["proceed_cautiously"] < risk["uninterrupted"] < risk["press_on"]
    run = start_survey_repair(game, offer)
    arrival = offer.forecast.transport.outbound + 1
    assert game.advance_until_decision(arrival) == arrival
    if option:
        decision, = game.get_pending_adventure_choices()
        assert decision["option_estimates"][option]["hazard_percent"] == risk[option]
        assert game.resolve_adventure_choice(run.adventure_id, option)
    else:
        assert not game.get_pending_adventure_choices()
    assert run.state == "exploring"
    policy = AdventurePolicyEngine(run)
    actual = hazard_threshold(policy.compute_injury_chance(policy.party_members(game.world)))
    assert risk[option or "uninterrupted"] == round(100 * actual, 1)


def test_a_changed_estimate_requires_fresh_consent(game):
    offer, = surveyed_repairs(game)
    site = game.world.get_location_by_id(offer.forecast.order.destination)
    site.danger = 10 if site.danger > 50 else 90
    updated, = surveyed_repairs(game)
    assert updated.hazard_percent != offer.hazard_percent
    before = deepcopy(game.to_dict())
    with pytest.raises(ValueError, match="Stale"):
        start_survey_repair(game, offer)
    assert before == game.to_dict()


def _assert_worksite_reports(world, run, facts):
    last = facts[-1]
    for locale, fiction in [("ja", ("引き返", "配送", "探索中", "wildland threat")),
                            ("en", ("withdrew", "Shipment", "expedition"))]:
        with use_locale(locale):
            monthly = build_monthly_report_card_view(world, last.year, last.month)
            assert render_event_record(last, world=world) in monthly.completed_adventures
            lines = [render_event_record(row, locale, world, strict=True) for row in facts]
            lines.extend(combat_log_lines_for_adventure(run, world))
            lines.append(_cargo_manifest(world, run))
            assert not any(word in text for text in lines for word in fiction), lines
    assert all("withdrew" not in line and "引き返" not in line for line in run.detail_log)


def _add_local_worker(game, seed):
    distant, = surveyed_repairs(game)
    site_id = distant.forecast.order.destination
    worker = Character("Nia", 24, "Female", "Human", "Warrior", char_id="nia", location_id=site_id)
    owner, site = AssetRef("character", worker.char_id), AssetRef("site", site_id)
    world = game.world
    world.add_character(worker)
    world.assets.seed_site(site_id)
    world.assets.transfer_stock("moon_silver", site, site, owner, site, 3,
                                operation_id="local-supply", tick=game.elapsed_days)
    game.rng.seed(seed)
    return distant, worker, owner, site


@pytest.mark.parametrize("seed, state, wound", [(1, "delivered", "none"), (3, "returned", "injured"),
                                                (0, "stranded", "dying")])
def test_survey_can_be_used_by_a_local_worker_instead_of_a_courier(game, seed, state, wound):
    distant, worker, owner, site = _add_local_worker(game, seed)
    world = game.world
    ui = Simulator.from_dict(deepcopy(game.to_dict()))
    api = FantasyAppService(game)
    local, far = api.handle_command({"command": "get_inscription_studies"}).data["repairs"]
    assert (local["carrier_id"], far["carrier_id"]) == ("nia", "mira")
    assert local["survey_id"] == far["survey_id"] == distant.survey_id
    result = api.handle_command({"command": "start_survey_repair", "offer": local}).data
    run = world.get_adventure_by_id(result["adventure_id"])
    assert show_studies(ui, _ctx("5", "1", "1")) and ui.to_dict() == game.to_dict()
    assert not surveyed_repairs(game) and silver(game) == 3
    game.advance_days(2)
    resumed = Simulator.from_dict(game.to_dict())
    game.advance_days(4)
    resumed.advance_days(4)
    assert resumed.to_dict() == game.to_dict()
    assert (run.objective.cargo.state, worker.injury_status) == (state, wound)
    assert silver(game) == 3
    facts = [world.get_event_by_id(key) for key in run.related_event_ids]
    assert [facts[1].kind, facts[-1].kind] == ["adventure_prepared", "adventure_work_ended"]
    assert all(row.kind not in ("adventure_arrived", "adventure_travel") for row in facts)
    _assert_worksite_reports(world, run, facts)
    for location in world.grid.values():
        location.recent_event_ids.clear()
    compact_world_history(world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
    loaded = Simulator.from_dict(game.to_dict()).world
    assert not loaded.completed_adventures
    if state == "delivered":
        row, = repair_history(loaded)
        assert row.survey.record_id == distant.survey_id and row.work.primary_actor_id == worker.char_id
        assert row.survey in loaded.get_event_causes(row.work.record_id)
        assert not loaded.assets.stocks.get(("moon_silver", owner, site))
    else:
        assert not repair_history(loaded) and loaded.assets.stocks["moon_silver", owner, site] == 3


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_plan_cautious_work_before_an_uninterrupted_trip(game, locale):
    with use_locale(locale):
        other = Simulator.from_dict(deepcopy(game.to_dict()))
        api = FantasyAppService(game)
        before = deepcopy(game.to_dict())
        offer, = api.handle_command({"command": "get_inscription_studies"}).data["repairs"]
        forecast = offer["forecast"]
        plan = offer["cautious_work"]
        assert plan["opening_day"] == forecast["opening_days"]["uninterrupted"] + 1
        assert plan["hazard_percent"] < offer["hazard_percent"]["uninterrupted"]
        ctx = _ctx("5", "2", "")
        assert not show_studies(game, ctx) and before == game.to_dict()
        assert tr("study.careful_hint") in ctx.out.text
        assert f"{plan['hazard_percent']:.1f}%" in ctx.out.text
        result = api.handle_command({"command": "start_survey_repair", "offer": offer, "cautious_work": True})
        assert result.data["days_advanced"] == 0
        assert show_studies(other, _ctx("5", "2", "1")) and other.to_dict() == game.to_dict()
        run = game.world.get_adventure_by_id(result.data["adventure_id"])
        assert run.objective.cargo.cautious_work and run.objective.pace == "standard"
        assert tr("repair.cautious_work") in _cargo_manifest(game.world, run)
        assert game.world.get_event_by_id(run.related_event_ids[0]).render_params["cautious_work"] is True
        game.advance_days(forecast["transport"]["outbound"] + 1)
        assert not game.get_pending_adventure_choices()
        assert run.state == "exploring" and run.schedule.segment_mode == "cautious"
        policy = AdventurePolicyEngine(run)
        actual = hazard_threshold(policy.compute_injury_chance(policy.party_members(game.world)))
        assert round(actual * 100, 1) == plan["hazard_percent"]
        assert run.schedule.next_step_tick == offer["elapsed_days"] + plan["opening_day"]
        resumed = Simulator.from_dict(json.loads(json.dumps(game.to_dict())))
        game.advance_days(1)
        assert run.objective.cargo.state == "in_transit"
        game.advance_days(60)
        resumed.advance_days(61)
        assert game.to_dict() == resumed.to_dict() and run.is_resolved
        assert run.objective.cargo.state == "delivered"
        history, = repair_history(game.world)
        assert history.reopening.absolute_day == offer["elapsed_days"] + plan["opening_day"]
        assert run.schedule.last_tick == offer["elapsed_days"] + plan["completion_day"]


@pytest.mark.parametrize("choice, mode", [(None, "cautious"), ("press_on", "swift"), ("retreat", "standard")])
def test_change_or_follow_survey_orders_on_arrival(game, choice, mode):
    game.rng.seed(4)
    offer, = surveyed_repairs(game)
    run = start_survey_repair(game, offer, cautious_work=True)
    game.advance_days(1 + offer.forecast.transport.outbound)
    assert run.pending_choice.default_option == "proceed_cautiously"
    assert game.resolve_adventure_choice(run.adventure_id, choice)
    assert run.schedule.segment_mode == mode
    if choice == "retreat":
        assert run.state == "returning"
    else:
        assert run.state == "exploring"
    resumed = Simulator.from_dict(deepcopy(game.to_dict()))
    game.advance_days(60)
    resumed.advance_days(60)
    assert game.to_dict() == resumed.to_dict()
    if choice == "retreat":
        assert run.objective.cargo.state == "returned" and silver(game) == 3


def test_only_a_verified_survey_can_prearrange_caution(game):
    before = deepcopy(game.to_dict())
    offer, = surveyed_repairs(game)
    order = offer.forecast.order
    api = FantasyAppService(game)
    command = {"command": "start_survey_repair", "offer": offer.to_dict()}
    for flag in (0, 1, None, "yes"):
        with pytest.raises(ValueError):
            api.handle_command(dict(command, cautious_work=flag))
    with pytest.raises(ValueError):
        game.start_cargo_transport(offer.carrier_id, order.destination, "moon_silver", 3,
                                   source_kind=offer.source_kind, repair=order, cautious_work=True)
    assert before == game.to_dict()
    run = start_survey_repair(game, offer, cautious_work=True)
    record = game.world.get_event_by_id(run.related_event_ids[0])
    assert record.render_params.pop("cautious_work") is True
    with pytest.raises(ValueError):
        game.to_dict()


@pytest.mark.parametrize("caution, outcome", [(False, "safe_return"), (True, "stranded")])
def test_survey_can_buy_safety_at_the_price_of_missing_the_last_day(game, caution, outcome):
    game.rng.seed(2)
    game.advance_days(5)
    day = game.elapsed_days
    offer, = surveyed_repairs(game)
    party, = offer.forecast.waiting
    assert party.days_left == offer.forecast.opening_day() == 23
    assert party.home_day(23) == 52
    assert offer.cautious_work.to_dict(offer.forecast)["home_days"] == {party.adventure_id: None}
    run = start_survey_repair(game, offer, cautious_work=caution)
    game.advance_days(55)
    assert run.objective.cargo.state == "delivered"
    history, = repair_history(game.world)
    assert history.reopening.absolute_day == day + (24 if caution else 23)
    ivo = game.world.get_adventure_by_id(party.adventure_id)
    assert ivo.outcome == outcome
    assert ivo.schedule.last_tick == day + (24 if caution else 52)


def test_local_worker_can_use_the_report_and_never_takes_a_trip(game):
    _add_local_worker(game, 1)
    near, far = surveyed_repairs(game)
    plan = near.cautious_work
    assert plan.transport.on_site and plan.transport.objective_day == 4
    assert near.carrier_id == "nia" and far.carrier_id == "mira"
    ctx = _ctx("5", "3", "1")
    assert show_studies(game, ctx)
    run = game.world.active_adventures[-1]
    assert run.character_id == "nia" and run.objective.cargo.cautious_work
    game.advance_days(3)
    assert run.state == "exploring" and run.schedule.segment_mode == "cautious"
    resume = Simulator.from_dict(deepcopy(game.to_dict()))
    game.advance_days(2)
    resume.advance_days(2)
    assert game.to_dict() == resume.to_dict() and run.is_resolved
    assert silver(game) == 3 and run.objective.cargo.state == "delivered"
    history, = repair_history(game.world)
    assert history.reopening.absolute_day == near.elapsed_days + plan.transport.objective_day
    assert run.schedule.last_tick == near.elapsed_days + plan.transport.completion_day
    assert all(game.world.get_event_by_id(key).kind != "adventure_travel" for key in run.related_event_ids)


@pytest.mark.parametrize("phase", ["traveling", "waiting_for_choice", "exploring", "press_on", "duration"])
def test_saved_work_must_follow_the_survey_or_the_actual_override(game, phase):
    if phase in ("waiting_for_choice", "press_on"):
        game.rng.seed(4)
    offer, = surveyed_repairs(game)
    run = start_survey_repair(game, offer, cautious_work=True)
    if phase != "traveling":
        game.advance_days(1 + offer.forecast.transport.outbound)
    if phase == "press_on":
        assert game.resolve_adventure_choice(run.adventure_id, phase)
    assert run.state == ("exploring" if phase in ("press_on", "duration") else phase)
    data = deepcopy(game.to_dict())
    saved, = (r for r in data["world"]["active_adventures"] if r["adventure_id"] == run.adventure_id)
    if phase == "waiting_for_choice":
        saved["pending_choice"]["default_option"] = "press_on"
    elif phase == "duration":
        saved["schedule"]["next_step_tick"] -= 1
    else:
        saved["schedule"]["segment_mode"] = "cautious" if phase == "press_on" else "swift"
    with pytest.raises(ValueError):
        Simulator.from_dict(data)
