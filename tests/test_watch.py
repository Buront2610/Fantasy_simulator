"""A bookmark follows real records and never enters a gameplay roll."""

from copy import deepcopy

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.character_model.death_resolution import mark_character_dead
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.app.archive_visits import archive_visits, consult_copy
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.relief import rescue_calls, start_rescue
from fantasy_simulator.world_event.watch import WatchTarget
from fantasy_simulator.app.watch import advance_until_watch, tracked_journeys, watch_summary
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_results import _result_menu_options, _show_result_context
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.ui.screen_watch import show_watch, watch_lines
from tests.test_adventure_decisions import _ctx
from tests.test_adventure_schedule import simulation, waiting  # noqa: F401


def _game():
    return Simulator(_build_default_world(12, seed=7), seed=1007, world_changes_per_year=1)


@pytest.fixture(scope="module")
def repaired():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "4"))
    return sim.to_dict()


def _trip(data):
    sim = Simulator.from_dict(deepcopy(data))
    visit = next(v for v in archive_visits(sim) if v.student_id == "mira" and "old" in v.words)
    mark_character_dead(sim.world.get_character_by_id("tess"), sim.world)
    run = consult_copy(sim, visit, "old")
    return sim, run, visit


@pytest.mark.parametrize("kind", ["location", "character"])
def test_same_days_same_world_when_watching_including_after_reload(kind, tmp_path):
    game = _game()
    raw = deepcopy(game.to_dict())
    assert "watch_target" not in raw
    control = Simulator.from_dict(raw)
    first = game.world.characters[0]
    target = WatchTarget(kind, first.char_id if kind == "character" else first.location_id)
    game.watch_target = target
    path = str(tmp_path / "watch.json")
    assert save_simulation(game, path)
    resumed = load_simulation(path, restore_locale=False)
    assert resumed.watch_target == target
    remaining = 3 * game.world.days_per_year
    while remaining:
        result = advance_until_watch(resumed, remaining)
        assert result["days_advanced"] > 0
        remaining -= result["days_advanced"]
        if result["choices"]:
            resumed.advance_days(remaining)
            break
    control.advance_years(3)
    resumed.watch_target = None
    assert resumed.to_dict() == control.to_dict()


@pytest.mark.parametrize("bad", [
    None, "", {"kind": "character", "target_id": "missing"}, {"kind": "location", "target_id": ["site"]},
    {"kind": "fake", "target_id": "mira"}, {"kind": "character", "target_id": "mira", "invalid": 0},
])
def test_invalid_bookmarks_are_rejected_at_command_and_load_boundaries(repaired, bad):
    game = Simulator.from_dict(deepcopy(repaired))
    before = deepcopy(game.to_dict())
    with pytest.raises(ValueError):
        FantasyAppService(game).handle_command({"command": "set_watch", "target": bad})
    assert game.to_dict() == before
    with pytest.raises(ValueError):
        Simulator.from_dict({**before, "watch_target": bad})


def test_ignored_news_and_previous_notifications_do_not_restop_the_clock(monkeypatch):
    game = _game()
    first, second = game.world.characters[:2]
    game.watch_target = WatchTarget("character", first.char_id)
    game._record_world_event("Seen", kind="battle", primary_actor_id=first.char_id)
    first.injury_status = "dying"
    records = []

    def run_day(month, day):
        if day == 1:
            game._record_world_event("Unrelated", kind="battle", primary_actor_id=second.char_id, severity=5)
        if day == 3:
            for name in ("A", "B"):
                records.append(game._record_world_event(name, kind="battle", primary_actor_id=first.char_id))

    monkeypatch.setattr(game, "_run_day", run_day)
    result = advance_until_watch(game, 10)
    assert result["days_advanced"] == 3 and result["reasons"] == ["news"]
    assert result["event_ids"] == [event.record_id for event in records]
    assert watch_summary(game)["latest_event_id"] == records[-1].record_id
    again = advance_until_watch(game, 5)
    assert again["days_advanced"] == 5 and again["reasons"] == ["limit"]


def test_site_watch_follows_road_endpoints_and_decisions_on_the_same_day(simulation, monkeypatch):  # noqa: F811
    game, run, _ = simulation
    game.watch_target = WatchTarget("location", run.destination)

    def run_day(month, day):
        game._record_world_event("Road", kind="route_blocked", location_id=run.origin,
                                 render_params={"from_location_id": run.origin, "to_location_id": run.destination})
        waiting(run)

    monkeypatch.setattr(game, "_run_day", run_day)
    result = advance_until_watch(game, 12)
    assert result["days_advanced"] == 1 and result["choices"]
    assert result["reasons"][0] == "decision" and result["event_ids"] == [game.world.event_records[-1].record_id]
    before = deepcopy(game.to_dict())
    for _ in range(2):
        result = advance_until_watch(game, 12)
        assert result["days_advanced"] == 0 and result["reasons"] == ["decision"]
    assert game.to_dict() == before


@pytest.mark.parametrize("option", ["press_on", None])
def test_manual_and_delegated_choices_keep_tracking_through_save(simulation, option):  # noqa: F811
    game, run, hero = simulation
    waiting(run)
    assert not tracked_journeys(game)
    assert game.resolve_adventure_choice(run.adventure_id, option)
    before = deepcopy(game.to_dict())
    restored = Simulator.from_dict(before)
    header = "\n".join(watch_lines(restored))
    assert hero.name in header
    assert [r.adventure_id for r in tracked_journeys(restored)] == [run.adventure_id]
    assert restored.to_dict() == before


def test_automatic_history_does_not_claim_a_player_action(simulation):  # noqa: F811
    game, run, _ = simulation
    waiting(run)
    game.advance_days(run.schedule.next_step_tick)
    assert game.world.get_events_by_kind("adventure_choice")
    assert watch_summary(game)["last_action_id"] is None


def test_posthumous_archive_reading_stops_at_learning_and_at_home_not_each_waypoint(repaired, tmp_path):
    game, run, visit = _trip(repaired)
    control = Simulator.from_dict(game.to_dict())
    service = FantasyAppService(game)
    watch = {"kind": "character", "target_id": "tess"}
    data = service.handle_command({"command": "set_watch", "target": watch}).to_dict()["data"]
    assert data["target"] == watch
    assert data == service.handle_command({"command": "get_watch"}).to_dict()["data"]
    assert data["journeys"][0]["purpose"] == "study"
    result = service.handle_command({"command": "advance_until_watch", "max_days": 360}).to_dict()["data"]
    assert result["days_advanced"] == 1 + visit.travel.outbound + visit.travel.handling
    assert result["changed_journeys"][0]["objective"] == "completed"
    assert [game.world.get_event_by_id(key).kind for key in result["event_ids"]] == ["archive_consulted"]
    assert run.outcome is None
    assert watch_summary(game)["latest_event_id"] == result["event_ids"][0]
    path = str(tmp_path / "learned.json")
    assert save_simulation(game, path)
    resumed = load_simulation(path, restore_locale=False)
    again = advance_until_watch(resumed, 360)
    assert again["days_advanced"] == visit.travel.returning
    assert again["changed_journeys"][0]["outcome"] == "safe_return"
    FantasyAppService(resumed).handle_command({"command": "clear_watch"})
    control.advance_days(result["days_advanced"] + again["days_advanced"])
    assert resumed.to_dict() == control.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_watch_controls_and_read_only_header_show_word_and_goal(repaired, locale):
    with use_locale(locale):
        game, run, visit = _trip(repaired)
        before = deepcopy(game.to_dict())
        for keys in [("",), ("2", ""), ("3", "")]:
            assert not show_watch(game, _ctx(*keys))
        assert game.to_dict() == before
        assert show_watch(game, _ctx("3", "1"))
        assert game.watch_target == WatchTarget("location", game.world.location_ids[0])
        assert show_watch(game, _ctx("2", "1"))
        assert game.watch_target == WatchTarget("character", "tess")
        ctx = _ctx("1")
        assert show_watch(game, ctx)
        assert run.objective.status == "completed" and run.outcome is None
        current = deepcopy(game.to_dict())
        _show_result_context(game, _result_menu_options(), ctx)
        header = "\n".join(watch_lines(game))
        word = "古い" if locale == "ja" else "old"
        assert header.count(word) == 1
        assert ctx.out.text.count(word) == 1
        assert visit.travel.objective_day == 23
        assert tr("adventure.goal_completed") in header and tr("state_returning") in header
        assert tr("status_dead") in header and tr("watch.well") in header
        assert "watch." not in ctx.out.text and game.to_dict() == current
        assert show_watch(game, _ctx("4"))
        assert game.watch_target is None and tracked_journeys(game) == [run]
        assert show_watch(game, _ctx("1"))
        assert tr("outcome_safe_return") in "\n".join(watch_lines(game))


def test_last_repair_points_to_its_first_independent_crossing(repaired):
    game = Simulator.from_dict(deepcopy(repaired))
    with use_locale("ja"):
        lines = watch_lines(game)
    assert any(game.world.get_character_by_id("tess").name in line for line in lines)
    assert any(game.world.get_character_by_id("mira").name in line for line in lines)


@pytest.mark.parametrize("mission", ["rescue", "study"])
@pytest.mark.parametrize("locale", ["ja", "en"])
def test_watch_keeps_the_destination_named_on_departure_after_rename_and_reload(repaired, mission, locale):
    with use_locale(locale):
        if mission == "rescue":
            game = Simulator.from_dict(deepcopy(repaired))
            run = start_rescue(game, rescue_calls(game)[0].plans[1])
        else:
            game, run, _ = _trip(repaired)
        old = game.world.location_name(run.destination)
        order = game.world.get_event_by_id(run.related_event_ids[0]).to_dict()
        assert watch_summary(game)["journeys"][0]["destination_at_departure"] == old
        game.world.rename_location(run.destination, "First name")
        game.world.rename_location(run.destination, "Ashuford")
        game = Simulator.from_dict(game.to_dict())
        before = game.to_dict()
        data = FantasyAppService(game).handle_command({"command": "get_watch"}).to_dict()["data"]
        journey, = data["journeys"]
        assert journey["destination"] == run.destination
        assert journey["destination_at_departure"] == old and journey["destination_now"] == "Ashuford"
        expected = tr("watch.renamed", original=old, current="Ashuford")
        assert any(expected in line for line in watch_lines(game))
        assert game.to_dict() == before
        result = advance_until_watch(game, 360)
        changed, = result["changed_journeys"]
        assert changed["destination_at_departure"] == old
        assert changed["destination_now"] == game.world.location_name(run.destination)
        assert game.world.get_event_by_id(run.related_event_ids[0]).to_dict() == order


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_a_pending_choice_replaces_directions_that_would_only_report_a_pause(simulation, locale):  # noqa: F811
    with use_locale(locale):
        game, run, _ = simulation
        waiting(run)
        ctx = _ctx()
        _show_result_context(game, _result_menu_options(), ctx)
        assert "[5] →" not in ctx.out.text
        assert tr("choice.prompt_now", year=game.world.year, month=game.current_month,
                  day=game.current_day, count=1, number=18) in ctx.out.text
