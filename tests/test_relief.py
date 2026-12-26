"""A second rescue follows real evidence, with no additional random dispatch lottery."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_objectives import dispatch_rescue, known_rescue_targets
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.relief import rescue_calls, start_rescue
from fantasy_simulator.app.watch import advance_until_watch, tracked_journeys
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_results import _result_menu_options, _show_result_context, _show_results
from fantasy_simulator.ui.screen_watch import show_watch, watch_lines
from fantasy_simulator.ui.ui_context import UIContext
from fantasy_simulator.world_history.retention import compact_world_history
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_decisions import _ctx


@pytest.fixture(scope="module")
def opening():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "4"))
    return sim.to_dict()


@pytest.fixture
def sim(opening):
    return Simulator.from_dict(deepcopy(opening))


def _resume(sim, path):
    assert save_simulation(sim, str(path))
    resumed = load_simulation(str(path), restore_locale=False)
    assert resumed.to_dict() == sim.to_dict()
    return resumed


@pytest.mark.parametrize("leader,day,home", [("mira", 36, 61), ("tess", 42, 77)])
def test_leader_brings_the_other_traveler_back_even_after_reload(sim, leader, day, home, tmp_path):
    service = FantasyAppService(sim)
    before = deepcopy(sim.to_dict())
    calls = service.handle_command({"command": "get_rescue_calls"}).to_dict()["data"]["calls"]
    assert calls == [call.to_dict() for call in rescue_calls(sim)]
    assert sim.to_dict() == before
    assert len(calls) == 1 and calls[0]["target_id"] == "ivo"
    plan = next(p for p in calls[0]["plans"] if p["leader_id"] == leader)
    assert plan["treatment_day"] == day
    assert plan["return_day"] == home
    actor = sim.world.get_character_by_id(leader)
    assert not known_rescue_targets(sim.world, actor)
    initial = actor.get_relationship("ivo")
    order = {"command": "start_rescue", "plan": plan}
    key = service.handle_command(order).to_dict()["data"]["adventure_id"]
    run, = tracked_journeys(sim)
    assert run.adventure_id == key and not rescue_calls(sim)
    dispatch = sim.world.get_event_by_id(run.related_event_ids[0])
    assert dispatch.render_params["player_action"] and plan["report_id"] in dispatch.cause_event_ids
    with pytest.raises(ValueError):
        service.handle_command(order)
    sent = _resume(sim, tmp_path / "out.json")
    result = advance_until_watch(sent, 360)
    assert result["days_advanced"] == day and result["changed_journeys"][0]["objective"] == "rescued"
    patient = sent.world.get_character_by_id("ivo")
    assert patient.active_adventure_id == key and patient.get_relationship(leader) == initial + 15
    back = _resume(sent, tmp_path / "treated.json")
    assert advance_until_watch(back, 360)["days_advanced"] == home - day
    patient = back.world.get_character_by_id("ivo")
    assert patient.location_id == plan["origin_id"] and patient.active_adventure_id is None
    assert patient.residence_location_id == "loc_ironvein_mine" and patient.care_adventure_id == key
    final = back.world.get_adventure_by_id(key)
    assert final.objective.status == "completed" and final.schedule.provisions > 0
    resumed = _resume(back, tmp_path / "handoff.json")
    resumed.advance_days(360)
    sim.advance_days(home + 360)
    assert sim.to_dict() == resumed.to_dict()


def test_road_reopening_restores_access_but_failed_attempt_to_leave_never_erases_the_report():
    sim = new_crossroads()
    play_opening(sim, _ctx("2", "4"))
    call, = rescue_calls(sim)
    assert call.target_id == "tess" and call.blocked == "no_route" and not call.plans
    before = deepcopy(sim.to_dict())
    assert not show_watch(sim, _ctx("6")) and sim.to_dict() == before
    sim.advance_days(56)
    assert sim.world.event_records[-1].summary_key == "events.journey_no_destination.summary"
    assert rescue_calls(sim) == [call]
    result = advance_until_watch(sim, 1080)
    assert result["reasons"] == ["rescue"]
    assert [sim.world.get_event_by_id(key).kind for key in result["event_ids"]] == ["route_reopened"]
    current, = rescue_calls(sim)
    assert current.report_id == call.report_id and len(current.plans) == 2


@pytest.mark.parametrize("key", ["condition_worsened", "journey", "injury_recovery", "dying_rescued"])
def test_newer_evidence_replaces_old_report_in_event_order_and_survives_compaction(sim, key):
    plan = rescue_calls(sim)[0].plans[0]
    sim._record_world_event("update", kind=key, primary_actor_id="ivo", location_id=plan.site_id)
    assert not rescue_calls(sim)
    compact_world_history(sim.world, max_event_records=0, recent_years=-1, max_completed_adventures=0)
    assert not rescue_calls(sim)
    with pytest.raises(ValueError, match="stale"):
        start_rescue(sim, plan)


def test_live_request_survives_removal_of_completed_party_and_rumor(sim):
    call, = rescue_calls(sim)
    sim.world.rumors.clear()
    compact_world_history(sim.world, max_event_records=0, recent_years=-1, max_completed_adventures=0,
                          max_rumor_archive=0)
    assert not sim.world.completed_adventures
    resumed = Simulator.from_dict(sim.to_dict())
    assert rescue_calls(resumed) == [call]
    run = start_rescue(resumed, call.plans[0])
    assert run.objective.evidence_event_id == call.report_id


@pytest.mark.parametrize("change", ["leader", "child", "target", "site", "clock", "relationship", "automated"])
def test_stale_or_unwitnessed_dispatch_cannot_consume_an_id_or_randomness(sim, change):
    plan = rescue_calls(sim)[0].plans[0]
    leader = sim.world.get_character_by_id(plan.leader_id)
    patient = sim.world.get_character_by_id(plan.target_id)
    if change == "leader":
        leader.injury_status = "injured"
    elif change == "child":
        leader.age = 0
    elif change == "target":
        patient.injury_status = "none"
    elif change == "site":
        patient.location_id = leader.location_id
    elif change == "clock":
        sim.adventure_steps_per_year = 0
    elif change == "relationship":
        leader.update_mutual_relationship(patient, -100)
    else:
        for event in sim.world.event_records:
            if event.primary_actor_id == patient.char_id:
                event.render_params.pop("player_action", None)
                event.render_params.pop("delegated", None)
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="stale"):
        start_rescue(sim, plan)
    assert sim.to_dict() == before


def test_old_bundle_cannot_offer_a_newborn_as_the_rescuer(sim):
    bundle = sim.world.setting_bundle
    assert bundle.world_definition.lifecycle_reference_lifespan_years == 80
    bundle.world_definition.lifecycle_reference_lifespan_years = None
    sim.world.apply_setting_bundle(bundle)
    sim.world.get_character_by_id("mira").age = 0
    assert [plan.leader_id for plan in rescue_calls(sim)[0].plans] == ["tess"]


def test_pending_decision_and_failed_dispatch_roll_back_cleanly(sim, monkeypatch):
    plan = rescue_calls(sim)[0].plans[0]
    before = deepcopy(sim.to_dict())
    with monkeypatch.context() as patch:
        patch.setattr(sim, "get_pending_adventure_choices", lambda: [object()])
        assert rescue_calls(sim)[0].blocked == "decision"
        with pytest.raises(ValueError, match="stale"):
            start_rescue(sim, plan)
    record = sim._record_world_event

    def fail(*args, **kwargs):
        record(*args, **kwargs)
        raise RuntimeError("dispatch failed")

    with monkeypatch.context() as patch:
        patch.setattr(sim, "_record_world_event", fail)
        with pytest.raises(RuntimeError, match="dispatch failed"):
            start_rescue(sim, plan)
    assert sim.to_dict() == before
    assert start_rescue(sim, plan).character_id == plan.leader_id


@pytest.mark.parametrize("change", [{"treatment_day": 36.0}, {"report_id": "missing"}, {"origin_id": "wrong"},
                                    {"leader_id": True}, {"extra": "x"}, {"return_day": 61.0}, {"return_day": 60},
                                    {"possible_words": False}, {"possible_words": 2}])
def test_modified_forecast_rejected_at_command_boundary(sim, change):
    plan = rescue_calls(sim)[0].plans[0]
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError):
        FantasyAppService(sim).handle_command({"command": "start_rescue", "plan": {**plan.to_dict(), **change}})
    assert sim.to_dict() == before


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_rescue_prompt_cancel_and_follow_through(sim, locale):
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        assert tr("watch.ready", count=2) in " ".join(watch_lines(sim))
        assert not show_watch(sim, _ctx("6", ""))
        assert sim.to_dict() == before
        ctx = _ctx("6", "2")
        assert show_watch(sim, ctx)
        assert "36" in ctx.out.text and "42" in ctx.out.text and "watch." not in ctx.out.text
        assert "61" in ctx.out.text and "77" in ctx.out.text
        run, = tracked_journeys(sim)
        assert run.character_id == "tess"
        for stage in ("rescued", "completed"):
            assert show_watch(sim, _ctx("1"))
            line = tr(f"watch.{stage}", patient=sim.world.get_character_by_id("ivo").name,
                      site=sim.world.location_name(run.origin))
            assert line in " ".join(watch_lines(sim))


@pytest.mark.parametrize("origin,day,home", [
    ("loc_coral_cove", 48, 89), ("loc_dragonbone_ridge", 59, 111), ("loc_elderroot_forest", 48, 89),
])
def test_distant_rescue_allows_the_entire_treatment_even_after_a_long_approach(sim, origin, day, home):
    sim.world.get_character_by_id("tess").location_id = origin
    sim.world.mark_location_visited(origin)
    before = deepcopy(sim.to_dict())
    plan = next(p for p in rescue_calls(sim)[0].plans if p.leader_id == "tess")
    assert (plan.treatment_day, plan.return_day) == (day, home)
    with pytest.raises(ValueError, match="stale"):
        start_rescue(sim, replace(plan, return_day=float(home)))
    assert sim.to_dict() == before
    run = start_rescue(sim, plan)
    sim.advance_days(day - 1)
    assert run.objective.status == "active"
    sim.advance_days(1)
    assert run.objective.status == "rescued"
    sim.advance_days(home - day - 1)
    assert not run.is_resolved
    sim.advance_days(1)
    assert run.objective.status == "completed"


def test_rescue_at_same_site_costs_one_tick_each_way_and_choice_delay_is_separate(sim):
    sim.world.get_character_by_id("tess").location_id = "loc_stormwatch_keep"
    plan = rescue_calls(sim)[0].plans[0]
    assert (plan.leader_id, plan.treatment_day, plan.return_day) == ("tess", 8, 9)
    run = start_rescue(sim, plan)
    assert advance_until_watch(sim, 60)["reasons"] == ["decision"]
    assert sim.world.get_event_by_id(run.related_event_ids[-1]).kind == "adventure_prepared"
    sim.resolve_adventure_choice(run.adventure_id, None)
    sim.advance_days(7)
    assert run.objective.status == "rescued"
    sim.advance_days(1)
    assert run.objective.status == "completed"


def test_route_home_counts_the_treated_scout_and_rejects_a_stale_return_day(sim):
    patient = sim.world.get_character_by_id("ivo")
    first = rescue_calls(sim)[0].plans[1]
    patient.skills["Track"] = 10
    second = rescue_calls(sim)[0].plans[1]
    assert second.treatment_day == first.treatment_day == 42
    assert (first.return_day, second.return_day) == (77, 72)
    assert patient.injury_status == "serious"
    with pytest.raises(ValueError, match="stale"):
        start_rescue(sim, first)
    run = start_rescue(sim, second)
    sim.advance_days(second.return_day - 1)
    assert run.objective.status == "rescued"
    sim.advance_days(1)
    assert run.objective.status == "completed"


@pytest.mark.parametrize("locale", ["ja", "en"])
@pytest.mark.parametrize("skill,count", [(20, 0), (40, 1), (62, 2)])
def test_rescue_forecasts_only_gaps_and_teaches_nothing_before_the_return(sim, locale, skill, count):
    with use_locale(locale):
        patient = sim.world.get_character_by_id("ivo")
        pupil = sim.world.get_character_by_id("tess")
        patient.known_languages["khazic"] = skill
        before = deepcopy(sim.to_dict())
        first, second = rescue_calls(sim)[0].plans
        assert first.possible_words == 0 and second.possible_words == count
        ctx = _ctx("6", "")
        assert not show_watch(sim, ctx)
        for key, quantity in (("one_word", 1), ("words", 2)):
            hint = tr(f"watch.{key}", reader=patient.name, pupil=pupil.name, count=quantity)
            assert ctx.out.text.count(hint) == int(quantity == count)
        assert not any(word in ctx.out.text for word in ("閉ざす", "番人", "guard", "'close'"))
        assert sim.to_dict() == before
        if count:
            patient.known_languages.clear()
            with pytest.raises(ValueError, match="stale"):
                start_rescue(sim, second)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_a_repair_on_the_rescuers_last_way_home_is_not_an_outbound_shortcut(sim, locale):
    with use_locale(locale):
        world = sim.world
        mira, tess = rescue_calls(sim)[0].plans
        assert not mira.last_crossing_id and not mira.road
        event = world.get_event_by_id(tess.last_crossing_id)
        assert event.kind == "adventure_repaired_crossing" and event.absolute_day == 55
        assert event.primary_actor_id == "tess" and event.render_params["builder_id"] == "mira"
        assert not tess.road
        ctx = _ctx("6", "")
        assert not show_watch(sim, ctx)
        assert tr("watch.return_road", event="").strip() in ctx.out.text
        assert "watch." not in ctx.out.text
        actor = world.get_character_by_id("tess")
        actor.location_id = "loc_frostpeak_summit"
        plan = next(p for p in rescue_calls(sim)[0].plans if p.leader_id == "tess")
        assert not plan.last_crossing_id and plan.road
        assert plan.road.route_id == "route_002" and plan.road.outbound_days_saved is None
        ctx = _ctx("6", "")
        assert not show_watch(sim, ctx)
        assert tr("watch.only_road", builder=world.get_character_by_id("mira").name,
                  origin=world.location_name("loc_frostpeak_summit"),
                  destination=world.location_name("loc_thornwood")) in ctx.out.text
        run = start_rescue(sim, plan)
        advance_until_watch(sim, 100)
        witness = world.get_event_by_id(run.related_event_ids[-1])
        assert witness.kind == "adventure_repaired_crossing"
        assert witness.render_params["days_saved"] is None
        assert witness.render_params["reopening_id"] == plan.road.reopening_id


def test_skipping_a_rescue_stops_when_the_patient_moves_even_if_help_was_available(sim, tmp_path):
    call, = rescue_calls(sim)
    sim.advance_days(203)
    assert sim.elapsed_days == 279 and rescue_calls(sim)[0].report_id == call.report_id
    resumed = _resume(sim, tmp_path / "eve.json")
    result = FantasyAppService(resumed).handle_command({"command": "advance_until_watch", "max_days": 360})
    data = result.to_dict()["data"]
    assert data["days_advanced"] == 1 and data["reasons"] == ["rescue"]
    assert data["changed_calls"] == [{"report_id": call.report_id, "target_id": "ivo", "status": "closed"}]
    event, = [resumed.world.get_event_by_id(key) for key in data["event_ids"]]
    assert event.kind == "journey" and event.primary_actor_id == "ivo" and event.location_id == "loc_ironvein_mine"
    assert not rescue_calls(resumed)
    sim.advance_days(1)
    assert resumed.to_dict() == sim.to_dict()
    assert advance_until_watch(resumed, 5)["reasons"] == ["limit"]
    sim.advance_days(5)
    assert resumed.to_dict() == sim.to_dict()


def test_a_route_closure_suspends_help_without_cancelling_the_report(sim, monkeypatch):
    call, = rescue_calls(sim)
    assert call.plans and call.target_id == "ivo"
    start = sim.elapsed_days

    def run_day(month, day):
        if sim.elapsed_days == start:
            sim._record_world_event("Training", kind="skill_training", primary_actor_id="ivo")
        else:
            sim.world.apply_route_blocked_change("route_007", sim.elapsed_days == start + 1,
                                                 recording=sim._world_change_recording())

    monkeypatch.setattr(sim, "_run_day", run_day)
    for expected, kind, days in (("blocked", "route_blocked", 2), ("available", "route_reopened", 1)):
        result = advance_until_watch(sim, 12)
        assert result["days_advanced"] == days and result["reasons"] == ["rescue"]
        assert result["changed_calls"] == [{"report_id": call.report_id, "target_id": "ivo", "status": expected}]
        assert [sim.world.get_event_by_id(key).kind for key in result["event_ids"]] == [kind]
    assert rescue_calls(sim)[0].report_id == call.report_id


def test_a_party_answering_the_report_closes_the_request_before_any_treatment(sim, monkeypatch):
    call, = rescue_calls(sim)
    patient = sim.world.get_character_by_id(call.target_id)
    leader = sim.world.get_character_by_id("tess")

    def run_day(month, day):
        dispatch_rescue(sim, [leader], patient, call.report_id)

    monkeypatch.setattr(sim, "_run_day", run_day)
    result = advance_until_watch(sim, 20)
    assert result["days_advanced"] == 1 and result["reasons"] == ["rescue"]
    assert result["changed_calls"] == [{"report_id": call.report_id, "target_id": "ivo", "status": "closed"}]
    event, = (sim.world.get_event_by_id(key) for key in result["event_ids"])
    assert event.kind == "adventure_started" and event.primary_actor_id == "tess"
    assert event.render_params["rescue_target_id"] == "ivo"
    assert patient.injury_status == "serious" and not rescue_calls(sim)


def test_losing_one_of_two_rescuers_does_not_stop_the_clock(sim, monkeypatch):
    call, = rescue_calls(sim)
    assert len(call.plans) == 2

    def run_day(month, day):
        actor = sim.world.get_character_by_id("mira")
        actor.injury_status = "injured"
        sim._record_world_event("Hurt", kind="condition_worsened", primary_actor_id=actor.char_id)

    monkeypatch.setattr(sim, "_run_day", run_day)
    result = advance_until_watch(sim, 2)
    assert result["days_advanced"] == 2 and result["reasons"] == ["limit"]
    assert result["changed_calls"] == [] and result["event_ids"] == []
    assert [p.leader_id for p in rescue_calls(sim)[0].plans] == ["tess"]


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_dispatch_directions_belong_to_the_results_prompt_not_the_party_picker(sim, locale):
    with use_locale(locale):
        menu = _result_menu_options()[1:]
        number = next(n for n, (key, _) in enumerate(menu, 1) if key == "advance_auto")
        ctx = _ctx()
        _show_result_context(sim, menu, ctx)
        assert tr("watch.send_hint", number=number) in ctx.out.lines
        assert f"[{number}] → [1]" in ctx.out.text and tr("watch.years", years=20) in ctx.out.text
        picker = _ctx("6", "")
        assert not show_watch(sim, picker)
        assert tr("watch.ready", count=2) in picker.out.text and "→ [6]" not in picker.out.text
        assert "watch." not in picker.out.text and "watch." not in ctx.out.text


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_the_worlds_reply_is_visible_after_the_menu_and_disappears_on_next_redraw(sim, locale):
    with use_locale(locale):
        inp = ScriptedInputBackend(answers=["1", ""],
                                   menu_keys=["advance_auto", "advance_auto", "back_to_main", "exit"])
        out = RecordingRenderBackend()
        _show_results(sim, UIContext(inp, out), has_unsaved_changes=False)
        assert sim.elapsed_days == 280
        start, after, cancel = [i for i, text in enumerate(out.lines) if text == tr("what_to_view")]
        patient = sim.world.get_character_by_id("ivo")
        assert patient.injury_status == "serious"
        notice = tr("watch.closed", name=patient.name, condition=tr("injury_status_serious"))
        assert tr("watch.send_hint", number=5) in "\n".join(out.lines[start:after])
        last = next(i for i in range(after, cancel) if tr("watch.last", event="").strip() in out.lines[i])
        assert out.lines.count(notice) == 1 and after < last < out.lines.index(notice) < cancel
        assert "Ironvein Mine" in "\n".join(out.lines[after:cancel])
        assert tr("unsaved_leave_prompt") in out.lines[cancel:]
