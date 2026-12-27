"""Stop on the day of a real find, or travel as planned. Nothing is done from the road."""

from copy import deepcopy

import pytest

from fantasy_simulator.adventure import CHOICE_PROCEED_CAUTIOUSLY
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.exploration import exploration_leaders, exploration_options, start_exploration
from fantasy_simulator.app.inscription_studies import departure_surveys, study_inscription, study_options
from fantasy_simulator.app.watch import advance_until_watch
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.ui.screen_watch import show_watch, watch_lines
from tests.support.study_day import FAILURES, verify_reading_retry
from tests.test_adventure_decisions import _ctx


def _closed_road():
    sim = Simulator(_build_default_world(12, 1), seed=1001, world_changes_per_year=1)
    sim.world.apply_route_blocked_change("route_009", True, recording=sim._world_change_recording())
    plan = next(p for a in exploration_leaders(sim) for p in exploration_options(sim, a.char_id)
                if p.destination == "loc_stormwatch_keep" and p.proficiency >= 35)
    return sim, plan


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_choose_a_reader_from_the_current_public_closure_without_revealing_the_find(locale):
    with use_locale(locale):
        sim, plan = _closed_road()
        world = sim.world
        request = {"command": "get_exploration_options", "leader_id": plan.leader_id}
        app = FantasyAppService(sim)
        before = deepcopy(sim.to_dict())
        response = app.handle_command(request).data
        assert plan.to_dict() in response["plans"]
        report, = response["closure_reports"][plan.destination]
        first = world.get_events_by_kind("route_blocked")[-1]
        assert report == {
            "route_id": "route_009", "closure_event_id": first.record_id, "destination": "loc_eastwatch_tower",
            "year": 1000, "month": 1, "day": 1,
        }
        actor_number = next(i for i, a in enumerate(exploration_leaders(sim), 1) if a.char_id == plan.leader_id)
        ctx = _ctx("7", str(actor_number), "")
        assert not show_watch(sim, ctx)
        assert tr("search.closure", site=world.location_name(report["destination"]),
                  year=1000, month=1, day=1) in ctx.out.text
        assert tr("search.survey_hint") in ctx.out.text
        assert before == sim.to_dict()
        world.apply_route_blocked_change("route_009", False, recording=sim._world_change_recording())
        assert plan.destination not in app.handle_command(request).data.get("closure_reports", {})
        sim.advance_days(1)
        world.apply_route_blocked_change("route_009", True, recording=sim._world_change_recording())
        current, = app.handle_command(request).data["closure_reports"][plan.destination]
        assert current["closure_event_id"] != first.record_id and current["day"] == 2
        world.get_event_by_id(current["closure_event_id"]).visibility = "private"
        assert plan.destination not in app.handle_command(request).data.get("closure_reports", {})


@pytest.fixture(scope="module")
def found():
    sim, plan = _closed_road()
    run = start_exploration(sim, plan, "lore_fragment")
    assert "decision" in advance_until_watch(sim, 100)["reasons"]
    assert not departure_surveys(sim)
    assert sim.resolve_adventure_choice(run.adventure_id, CHOICE_PROCEED_CAUTIOUSLY)
    assert "journey" in advance_until_watch(sim, 100)["reasons"]
    assert run.itinerary.departure_tick == sim.elapsed_days and run.state == "returning"
    return sim.to_dict()


@pytest.fixture
def sim(found):
    return Simulator.from_dict(deepcopy(found))


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_same_day_offer_is_optional_and_advances_the_survey_not_the_trip(sim, tmp_path, locale):
    with use_locale(locale):
        option, = study_options(sim)
        world = sim.world
        run = world.get_adventure_by_id(option.departure_id)
        day = sim.elapsed_days
        arrival, food = run.itinerary.arrival_tick, run.schedule.provisions
        assert option.survey.route_id == "route_009" and option.site_id == run.destination
        before = deepcopy(sim.to_dict())
        lines = watch_lines(sim, number=5, studies=25)
        assert any("[25]" in line and run.character_name in line
                   and world.location_name(option.survey.destination) in line for line in lines)
        ctx = _ctx("")
        assert not show_studies(sim, ctx)
        assert tr("study.delay") in ctx.out.text and before == sim.to_dict()

        path = str(tmp_path / "field.json")
        assert save_simulation(sim, path)
        direct = load_simulation(path)
        assert direct and study_options(direct) == [option]
        assert show_studies(sim, _ctx("1"))
        assert sim.elapsed_days == day + 1 == run.itinerary.departure_tick
        assert run.itinerary.arrival_tick == arrival + 1 == run.schedule.next_step_tick
        assert run.schedule.provisions == food - 1
        assert not study_options(sim)
        note, = world.get_events_by_kind("inscription_studied")
        assert note.location_id == run.destination
        assert world.assets.operations[option.custody_operation]["event_id"] in note.cause_event_ids
        assert option.survey.closure_event_id in note.cause_event_ids
        assert save_simulation(sim, path)
        resumed = load_simulation(path)
        assert resumed and resumed.to_dict() == sim.to_dict()
        for game in (sim, direct, resumed):
            advance_until_watch(game, 150)
            assert game.world.get_adventure_by_id(run.adventure_id).is_resolved
        assert direct.elapsed_days + 1 == sim.elapsed_days
        assert not direct.world.get_events_by_kind("inscription_studied")
        assert resumed.to_dict() == sim.to_dict()


@pytest.mark.parametrize("change", ["travel", "language", "injury", "reopen", "food", "paused", "receipt"])
def test_cannot_delay_from_the_road_or_without_an_available_local_reader_and_current_clue(sim, change):
    option, = departure_surveys(sim)
    reader = sim.world.get_character_by_id(option.reader_id)
    run = sim.world.get_adventure_by_id(option.departure_id)
    if change == "travel":
        sim.advance_days(1)
        assert run.itinerary.active_leg and run.itinerary.current_site_id == run.destination
    elif change == "language":
        reader.known_languages.clear()
    elif change == "injury":
        reader.injury_status = "serious"
    elif change == "reopen":
        sim.world.apply_route_blocked_change("route_009", False, recording=sim._world_change_recording())
    elif change == "food":
        run.schedule.provisions = 1
    elif change == "paused":
        sim.adventure_steps_per_year = 0
    else:
        sim.world.assets.operations[option.custody_operation]["tick"] -= 1
    assert not departure_surveys(sim)
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="no longer available"):
        study_inscription(sim, option)
    assert before == sim.to_dict()


def test_paid_delay_is_explicit_in_service_and_cannot_be_replayed(sim):
    api = FantasyAppService(sim)
    option, = api.handle_command({"command": "get_inscription_studies"}).data["options"]
    assert option["departure_id"] and option["delay_days"] == 1
    command = {"command": "study_inscription", "option": option}
    before = deepcopy(sim.to_dict())
    for bad in [dict(option, delay_days=True), dict(option, departure_id="another")]:
        with pytest.raises(ValueError, match="study option"):
            api.handle_command(dict(command, option=bad))
    assert before == sim.to_dict()
    result = api.handle_command(command).data
    assert result["days_advanced"] == 1 and sim.world.get_event_by_id(result["record_id"])
    after = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="study option"):
        api.handle_command(command)
    assert after == sim.to_dict()


@pytest.mark.parametrize("method", FAILURES)
def test_interrupted_reading_can_be_retried(sim, method, monkeypatch):
    option, = departure_surveys(sim)
    verify_reading_retry(sim, lambda g: study_inscription(g, option), method, monkeypatch)
