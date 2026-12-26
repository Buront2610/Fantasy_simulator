"""Players can seek a real first crossing. The route, risk and target are checked again at departure."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.adventure.itinerary import TravelLeg
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.relief import rescue_calls, start_rescue
from fantasy_simulator.app.repair_outings import _shortlist, repair_outings
from fantasy_simulator.character import Character
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_travel import estimate_transport
from fantasy_simulator.simulation.roadwork import exploration_shortcut
from fantasy_simulator.ui.screen_exploration import request_repair_outing
from fantasy_simulator.ui.screen_watch import show_watch, watch_lines
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.repairs import repair_history
from tests.test_adventure_cargo import cargo_world, finish  # noqa: F401
from tests.test_adventure_decisions import _ctx
from tests.test_adventure_routes import advance_due
from tests.test_road_repair import closure, send  # noqa: F401


@pytest.fixture
def opened(closure):  # noqa: F811
    sim, hero, order = closure
    sim.world.get_location_by_id("destination").region_type = "forest"
    finish(sim, send(sim, hero, order))
    assert not repair_outings(sim)  # The builder crossed on the way back.
    scout = Character("Rin", 25, "Female", "Human", "Warrior", char_id="rin", location_id="home")
    sim.world.add_character(scout)
    return sim


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_preview_does_not_send_a_party_or_claim_a_crossing(opened, locale):
    sim = opened
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        offer, = repair_outings(sim)
        assert offer.plan.leader_id == "rin" and offer.builder_id == "carrier"
        assert offer.outbound_days_saved == offer.leg_days_saved > 0
        home, = sim.world.get_events_by_kind("adventure_cargo_returned")
        expected = tr("events.adventure_repair_returned.summary", name="Carrier")
        assert render_event_record(home, world=sim.world) == expected
        hint = tr("search.crossing_hint", number=5, name="Rin", site=sim.world.location_name("destination"),
                  effect=tr("search.shortcut", days=offer.outbound_days_saved))
        lines = watch_lines(sim, number=5)
        assert hint in lines and tr("watch.repair") in " ".join(lines)
        for answers in [("",), ("8", ""), ("8", "1", "")]:
            ctx = _ctx(*answers)
            assert not show_watch(sim, ctx)
            assert tr("search.crossing") in ctx.out.text
            if len(answers) > 1:
                assert "Rin" in ctx.out.text
                assert tr("search.road_segment", builder="Carrier", first=sim.world.location_name("home"),
                          second=sim.world.location_name("destination")) in ctx.out.text
                assert tr("search.shortcut", days=offer.outbound_days_saved) in ctx.out.text
            assert sim.to_dict() == before and repair_history(sim.world)[0].first_crossing is None
        assert show_watch(sim, _ctx("8", "1", "1"))
        run, = sim.world.active_adventures
        assert run.character_id == "rin" and run.destination == "destination"
        assert run.objective.sought_asset == offer.plan.targets[0]
        assert repair_history(sim.world)[0].first_crossing is None
        advance_due(sim, run)
        crossing = repair_history(sim.world)[0].first_crossing
        assert crossing.primary_actor_id == "rin"
        assert crossing.render_params["days_saved"] == offer.leg_days_saved
        assert crossing.render_params["reopening_id"] == offer.reopening_id
        assert not repair_outings(sim)
        assert hint not in watch_lines(sim, number=5)


def test_service_and_cli_use_the_same_checked_expedition(opened):
    sim = opened
    service = FantasyAppService(sim)
    before = deepcopy(sim.to_dict())
    offer, = service.handle_command({"command": "get_exploration_options"}).data["repair_outings"]
    assert offer == repair_outings(sim)[0].to_dict()
    order = {"command": "start_exploration", "plan": offer["plan"], "target": offer["plan"]["targets"][0],
             "reopening_id": offer["reopening_id"]}
    with pytest.raises(ValueError, match="reopening"):
        service.handle_command({**order, "reopening_id": "different"})
    assert sim.to_dict() == before
    same = Simulator.from_dict(deepcopy(before))
    service.handle_command(order)
    assert show_watch(same, _ctx("8", "1", "1"))
    assert sim.to_dict() == same.to_dict()


def test_offer_observed_on_a_different_day_is_rechecked_before_dispatch(opened):
    old = repair_outings(opened)
    opened.advance_days(1)
    assert repair_outings(opened) and old != repair_outings(opened)
    before = deepcopy(opened.to_dict())
    ctx = _ctx("1", "1")
    assert not request_repair_outing(opened, ctx, old)
    assert tr("search.crossing_changed") in ctx.out.text
    assert opened.to_dict() == before


def test_no_credit_after_reclosure_or_an_unrelated_reopening(opened):
    sim = opened
    order, = repair_outings(sim)
    for blocked in (True, False):
        sim.world.apply_route_blocked_change(order.route_id, blocked, recording=sim._world_change_recording())
        assert not repair_outings(sim)
        ctx = _ctx("")
        assert not show_watch(sim, ctx)
        assert tr("search.crossing") not in ctx.out.text
        assert "[8]" not in " ".join(watch_lines(sim, number=5))


def test_an_earlier_arrival_and_lower_site_risk_are_separate_offers(opened):
    row, = repair_outings(opened)
    plan = row.plan

    def alternate(risk, days):
        return replace(row, plan=replace(plan, travel=plan.travel._replace(outbound=days),
                                         swift=replace(plan.swift, hazard_percent=risk + 10),
                                         cautious=replace(plan.cautious, hazard_percent=risk)))

    fast, slow, lower = alternate(30, 2), alternate(30, 3), alternate(10, 4)
    assert _shortlist([slow, fast]) == [fast]
    assert _shortlist([slow, lower, fast]) == [fast, lower]
    assert lower.lowest_hazard() == ("proceed_cautiously", 10)


def test_segment_saving_is_not_a_promise_about_the_whole_trip(opened):
    sim = opened
    actor = sim.world.get_character_by_id("rin")
    leg = TravelLeg("waypoint", "destination", 1, "bridge")
    graph = {
        "home": (TravelLeg("home", "waypoint", 1), TravelLeg("home", "destination", 2)),
        "waypoint": (leg, TravelLeg("waypoint", "home", 1)),
        "destination": (TravelLeg("destination", "home", 1),),
    }
    duration = estimate_transport(sim.world, actor, "destination", sim._adventure_interval(),
                                  network=graph, purpose="explore").outbound
    saved, segment = exploration_shortcut(sim, graph, actor, "destination", duration, leg)
    assert saved == 0 and segment > 0
    graph["home"] = graph["home"][:1]
    assert exploration_shortcut(sim, graph, actor, "destination", duration, leg) == (None, None)


@pytest.fixture
def reported(opened):
    sim = opened
    patient = Character("Kai", 25, "Male", "Human", "Warrior", char_id="kai", location_id="destination",
                        residence_location_id="home", injury_status="serious")
    sim.world.add_character(patient)
    sim._record_world_event("order", kind="adventure_started", primary_actor_id="kai", location_id="home",
                            render_params={"adventure_id": "past", "player_action": True})
    sim._record_world_event("injury", kind="adventure_injured", primary_actor_id="kai", location_id="destination",
                            render_params={"adventure_id": "past"})
    return sim


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_rescue_prices_the_scout_at_rescue_pace_and_distinguishes_the_actual_crossing(reported, locale):
    sim, world = reported, reported.world
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        call, = rescue_calls(sim)
        plans = {p.leader_id: p for p in call.plans}
        assert plans["carrier"].road is None
        plan = plans["rin"]
        assert plan.road.builder_id == "carrier" and plan.road.route_id == "shortcut"
        assert plan.road.outbound_days_saved == 6 + 11 - 6
        assert plan.treatment_day == 1 + 6 + 6
        ctx = _ctx("6", "")
        assert not show_watch(sim, ctx)
        msg = tr("watch.shortcut", builder="Carrier", origin=world.location_name("home"),
                 destination=world.location_name("destination"), days=11)
        assert ctx.out.text.count(msg) == 1
        assert repair_history(world)[0].first_crossing is None
        with pytest.raises(ValueError, match="stale"):
            start_rescue(sim, replace(plan, road=replace(plan.road, outbound_days_saved=11.0)))
        assert before == sim.to_dict()
        run = start_rescue(sim, plan)
        advance_due(sim, run)
        crossing = repair_history(world)[0].first_crossing
        assert crossing.record_id in run.related_event_ids
        assert crossing.render_params["days_saved"] == 11
        assert crossing.render_params["reopening_id"] == plan.road.reopening_id
        assert render_event_record(crossing, world=world) in " ".join(watch_lines(sim))


def test_reclosure_and_unrelated_reopening_with_identical_duration_cannot_reuse_credit(reported):
    sim = reported
    plan = next(p for p in rescue_calls(sim)[0].plans if p.leader_id == "rin")
    assert plan.road
    for blocked in (True, False):
        sim.world.apply_route_blocked_change("shortcut", blocked, recording=sim._world_change_recording())
        current = next(p for p in rescue_calls(sim)[0].plans if p.leader_id == "rin")
        assert not current.road
        assert current.treatment_day == plan.treatment_day + (11 if blocked else 0)
        with pytest.raises(ValueError, match="stale"):
            start_rescue(sim, plan)
