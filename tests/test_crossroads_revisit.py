"""Read the letters again while the underlying decision is still open."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.crossroads import can_revisit_opening, new_crossroads, opening_hazards, opening_repairs
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.ui.screen_cargo import work_plan
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_results import (
    _result_menu_options, _show_result_context, _show_results, _update_dirty_state_for_action,
)
from fantasy_simulator.ui.ui_context import UIContext
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_decisions import _ctx


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_recheck_any_route_without_accepting_even_one_order(locale):
    with use_locale(locale):
        sim = new_crossroads()
        before = deepcopy(sim.to_dict())
        ctx = _ctx("6", "9", "2", "1", "", "")
        play_opening(sim, ctx)
        assert ctx.out.text.count(tr("invalid_input").strip()) == 1
        for plan in opening_repairs(sim):
            assert work_plan(plan, opening_hazards(sim, plan)) in ctx.out.text
        assert sim.to_dict() == before
        options = _result_menu_options(sim)
        assert len(options) == 26 and options[17] == ("resume_crossroads", tr("crossroads.resume"))
        _show_result_context(sim, options[1:], ctx)
        assert tr("crossroads.revisit", number=17, map=9, save=18) in ctx.out.text
        assert not _update_dirty_state_for_action("resume_crossroads", sim, _ctx(""))
        assert _update_dirty_state_for_action("resume_crossroads", sim, _ctx(""), current_dirty=True)
        assert sim.to_dict() == before


@pytest.mark.parametrize("survey", [(), ("4",), ("5",), ("4", "5"), ("5", "5")])
def test_return_after_loading_can_make_the_same_choice_with_the_same_future(survey, tmp_path):
    with use_locale("ja"):
        sim = new_crossroads()
        play_opening(sim, _ctx(*survey, ""))
        expected = deepcopy(sim.to_dict())
        filename = str(tmp_path / "couriers.json")
        assert save_simulation(sim, filename)
        other = load_simulation(filename, restore_locale=False)
        assert can_revisit_opening(other)
        assert len(opening_repairs(other)) == 2 + len(survey)
        assert other.to_dict() == expected
        play_opening(sim, _ctx("1", "4"))
        menu = ["resume_crossroads", "resume_crossroads", "back_to_main", "exit"]
        answers = ["6", "1", "", "", "1", "4"]
        ctx = UIContext(ScriptedInputBackend(answers=answers, menu_keys=menu), RecordingRenderBackend())
        _show_results(other, ctx, has_unsaved_changes=False)
        assert ctx.out.lines.count(tr("crossroads.title")) == 2
        assert tr("unsaved_leave_prompt") in ctx.out.lines
        assert other.to_dict() == sim.to_dict()
        assert not can_revisit_opening(other)
        assert _result_menu_options(other) == _result_menu_options()
        sim.advance_days(30)
        other.advance_days(30)
        assert other.to_dict() == sim.to_dict()


def test_a_road_revealed_today_keeps_its_report_when_accepted_from_the_letters():
    sim = new_crossroads()
    assert _update_dirty_state_for_action("resume_crossroads", sim, _ctx("5", ""))
    assert sim.elapsed_days == 31
    plans = opening_repairs(sim)
    direct, other = plans[1:]
    assert direct.opening_day() == other.opening_day() == 23
    assert [plan.waiting[0].home_day(plan.opening_day()) for plan in plans[1:]] == [38, 52]
    assert opening_hazards(sim, other).uninterrupted < opening_hazards(sim, direct).uninterrupted
    ctx = _ctx("6", "3", "", "3")
    assert _update_dirty_state_for_action("resume_crossroads", sim, ctx)
    repair, = sim.world.get_events_by_kind("adventure_road_repaired")
    assert repair.render_params["repair"] == other.order.to_dict()
    assert repair.render_params["survey_id"] in repair.cause_event_ids
    assert "Eastwatch Tower" in ctx.out.text


@pytest.mark.parametrize("reason", ["departed", "decision", "stale", "disabled"])
def test_no_revival_of_a_lost_opportunity_or_override_of_a_pending_choice(reason):
    sim = new_crossroads()
    if reason == "departed":
        sim.advance_days(4)  # Mira is no longer at the depot.
    elif reason == "decision":
        play_opening(sim, _ctx("1", ""))
        assert sim.get_pending_adventure_choices()
    elif reason == "stale":
        sim.world.assets.operations.pop("crossroads:letter:tess")
    else:
        sim.adventure_steps_per_year = 0
    assert _result_menu_options(sim) == _result_menu_options()
    assert not _update_dirty_state_for_action("resume_crossroads", sim, _ctx("1", "4"))


def test_changing_language_preserves_the_actual_actors_and_location_names():
    with use_locale("ja"):
        sim = new_crossroads()
    with use_locale("en"):
        ctx = _ctx("")
        play_opening(sim, ctx)
        actors = [sim.world.get_character_by_id(key).name for key in ("tess", "ivo", "mira")]
        assert tr("crossroads.people", first=actors[0], second=actors[1]) in ctx.out.lines
        assert tr("crossroads.stock", name=actors[2], silver=3) in ctx.out.lines
        assert "Thornwood" in ctx.out.text and "Ironvein Mine" in ctx.out.text


@pytest.mark.parametrize(("locale", "survey"), [("ja", "4"), ("en", "5")])
def test_report_survives_the_carrier_leaving_the_depot_during_the_survey(locale, survey):
    with use_locale(locale):
        sim = new_crossroads()
        sim.advance_days(3)
        assert can_revisit_opening(sim)
        before = deepcopy(sim.world.assets.stocks)
        ctx = _ctx(survey, "1")
        assert _update_dirty_state_for_action("resume_crossroads", sim, ctx)
        mira = sim.world.get_character_by_id("mira")
        assert sim.elapsed_days == 34 and not can_revisit_opening(sim)
        assert sim.world.assets.stocks == before
        assert sim.world.get_events_by_kind("inscription_studied")[-1].render_params["survey"]
        assert tr("crossroads.where", name=mira.name, site=sim.world.location_name(mira.location_id)) in ctx.out.text
        assert tr("crossroads.unavailable") in ctx.out.text
        assert ctx.out.text.count(tr("crossroads.details")) == 1
        assert ctx.inp.read_line() == "1"


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_use_ivos_report_to_plan_an_extra_day_of_work_without_delaying_travel(locale):
    with use_locale(locale):
        fast, careful = new_crossroads(), new_crossroads()
        play_opening(fast, _ctx("5", "3"))
        ctx = _ctx("5", "7")
        play_opening(careful, ctx)
        assert tr("crossroads.survey_order") in ctx.out.text
        assert "7. " in ctx.out.text and "Eastwatch Tower" in ctx.out.text
        assert "11.3%" in ctx.out.text
        for game, day, home in ((fast, 23, 52), (careful, 24, 53)):
            repair, = game.world.get_events_by_kind("adventure_road_repaired")
            assert repair.absolute_day == 31 + day
            assert repair.render_params["survey_id"] in repair.cause_event_ids
            assert repair.render_params["quantity"] == 3
            if game.elapsed_days < 31 + home:
                game.advance_days(31 + home - game.elapsed_days)
            ivo, = (trip for trip in game.world.completed_adventures if trip.character_id == "ivo")
            assert ivo.outcome == "safe_return" and ivo.schedule.last_tick == 31 + home
        assert tr("crossroads.days", due=28, opens=24, home=tr("repair.arrival", day=53)) in ctx.out.text


def test_compare_or_cancel_after_a_survey_without_authorizing_work():
    game = new_crossroads()
    play_opening(game, _ctx("5", ""))
    before = deepcopy(game.to_dict())
    ctx = _ctx("6", "3", "", "")
    play_opening(game, ctx)
    assert tr("crossroads.survey_order") in ctx.out.text
    assert tr("crossroads.survey_estimate", day=24, risk="11.3%") in ctx.out.text
    assert before == game.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_two_survey_choices_keep_the_deadline_and_the_worker_attached_to_their_own_road(locale):
    with use_locale(locale):
        game = new_crossroads()
        ctx = _ctx("5", "5", "8", "4")
        play_opening(game, ctx)
        assert tr("crossroads.too_late", due=14, opens=16) in ctx.out.text
        assert tr("crossroads.too_late", due=14, opens=17) in ctx.out.text
        assert tr("crossroads.days", due=27, opens=24, home=tr("repair.arrival", day=53)) in ctx.out.text
        dispatch, = (e for e in game.world.get_events_by_kind("adventure_started")
                     if e.render_params.get("cautious_work"))
        notes = [e for e in game.world.get_events_by_kind("inscription_studied") if e.render_params.get("survey")]
        assert [note.primary_actor_id for note in notes] == ["ivo", "tess"]
        assert dispatch.primary_actor_id == "mira"
        assert dispatch.render_params["survey_id"] == notes[-1].record_id
