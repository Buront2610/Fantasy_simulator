"""The opening uses real shipments, choices, archives and subsequent months of the main game."""

from copy import deepcopy
import sys

import pytest

from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.i18n import get_locale, set_locale, tr, use_locale
from fantasy_simulator.main import main
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.app.crossroads import DEPOT, JOURNEYS, new_crossroads, opening_repairs, send_mira
from fantasy_simulator.ui.screen_cargo import repair_lines
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_language.inscriptions import read_inscription
from tests.test_adventure_decisions import _ctx


def test_a_journey_cannot_pull_a_courier_off_their_itinerary(tmp_path):
    sim = new_crossroads()
    send_mira(sim, opening_repairs(sim)[0].order)
    sim.advance_days(1)
    carrier = sim.world.get_character_by_id("mira")
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="unavailable"):
        sim.event_system.event_journey(carrier, sim.world, rng=sim.rng)
    assert sim.to_dict() == before
    path = str(tmp_path / "courier.json")
    assert save_simulation(sim, path)
    assert load_simulation(path, restore_locale=False).to_dict() == before


def silver(sim):
    return sim.world.assets.stocks.get(("moon_silver", AssetRef("character", "mira"), AssetRef("site", DEPOT)), 0)


@pytest.mark.parametrize("index, earliest", [(0, 9), (1, 23)])
@pytest.mark.parametrize("answer, option, extra", [("1", "press_on", 1), ("2", "proceed_cautiously", 2)])
def test_repair_forecast_includes_dispatch_decision_and_waiting_party_return(index, earliest, answer, option, extra):
    sim = new_crossroads()
    start = sim.elapsed_days
    plan = opening_repairs(sim)[index]
    data = plan.to_dict()
    party, = data["waiting"]
    assert data["opening_days"]["uninterrupted"] == earliest
    assert data["opening_days"][option] == earliest + extra
    assert party["home_days"][option] == earliest + extra + 1 + 14
    for locale in ("ja", "en"):
        with use_locale(locale):
            lines = repair_lines(sim.world, plan)
            assert str(data["opening_days"][option]) in lines[2]
            assert str(party["home_days"][option]) in lines[3]
    play_opening(sim, _ctx(str(index + 1), answer))
    work, = sim.world.get_events_by_kind("adventure_road_repaired")
    home = next(event for event in sim.world.get_events_by_kind("adventure_cargo_returned")
                if event.primary_actor_id == party["character_id"])
    assert data["opening_days"][option] == work.absolute_day - start
    assert party["home_days"][option] == home.absolute_day - start


def test_both_roads_are_real_options_in_the_same_opening_without_a_default_purchase():
    sim = new_crossroads()
    assert sim.starting_population == 3
    closures = sim.world.get_events_by_kind("route_blocked")
    assert len(closures) == 4
    assert {(e.year, e.month, e.day, e.absolute_day) for e in closures} == {(1000, 1, 17, 17)}
    before = deepcopy(sim.to_dict())
    plans = opening_repairs(sim)
    assert [(p.order.route_id, p.waiting[0].character_id, p.waiting[0].days_left,
             p.transport.outbound + p.transport.handling) for p in plans] == [
        ("route_002", "tess", 16, 8), ("route_007", "ivo", 29, 22)]
    assert all(p.waiting[0].in_time for p in plans)
    assert all(run.objective.cargo.state == "delivered" for run in sim.world.active_adventures)
    ctx = _ctx("x", "99", "")
    play_opening(sim, ctx)
    assert ctx.out.text.count(tr("invalid_input").strip()) == 2
    assert sim.to_dict() == before and silver(sim) == 3


@pytest.mark.parametrize("index,language", [(0, "sindral"), (1, "khazic")])
@pytest.mark.parametrize("locale", ["ja", "en"])
def test_choice_brings_one_reader_home_and_changes_one_word_not_the_source(tmp_path, index, language, locale):
    with use_locale(locale):
        sim = new_crossroads()
        key, home, target = JOURNEYS[index]
        other = JOURNEYS[1 - index][0]
        reader = sim.world.get_character_by_id(key)
        item = sim.world.assets.artifacts[f"artifact:{target}:lore"]
        assert item.custodian == AssetRef("character", key)
        before = read_inscription(sim.world, item, reader.known_languages)
        assert "road" not in before.recognized_roots
        ctx = _ctx(str(index + 1), "4")
        play_opening(sim, ctx)
        results = {r.character_id: r for r in sim.world.completed_adventures}
        assert results[key].outcome == "safe_return"
        assert results[other].outcome == "stranded"
        assert results["mira"].outcome == "safe_return"
        assert sim.world.get_character_by_id(key).location_id == home
        assert silver(sim) == 0
        crossing, = sim.world.get_events_by_kind("adventure_repaired_crossing")
        assert crossing.primary_actor_id == key and crossing.render_params["builder_id"] == "mira"
        assert crossing.render_params["days_saved"] is None
        other_road = [e for e in sim.world.get_events_by_kind("route_reopened")
                      if e.record_id not in crossing.cause_event_ids]
        assert len(other_road) == (1 if key == "tess" else 0)
        for event in other_road:
            message = tr("crossroads.other_road", news=render_event_record(event, world=sim.world))
            assert tr("crossroads.day", day=event.absolute_day - 30, news=message) in ctx.out.text
        assert item.inscription and ctx.out.text.count(item.inscription) == 2
        decision = sim.world.get_events_by_kind("adventure_choice")[-1]
        assert decision.render_params["delegated"]
        path = str(tmp_path / "crossroads.json")
        assert save_simulation(sim, path)
        game = load_simulation(path, restore_locale=False)
        assert game.to_dict() == sim.to_dict()
        assert game.world.assets.artifacts[item.artifact_id] == item
        loan, = [c for c in game.world.language_evolution_history if c.kind == "borrowing"]
        assert loan.language_key == language and loan.payload["root_key"] == "road"
        assert loan.cause_event_id in crossing.cause_event_ids
        after = read_inscription(game.world, item, game.world.get_character_by_id(key).known_languages)
        assert after.text == before.text and after.recognized_roots == before.recognized_roots | {"road"}
        assert after.partial_gloss(locale) in ctx.out.text
        game.advance_days(360)
        sim.advance_days(360)
        assert game.to_dict() == sim.to_dict()


@pytest.mark.parametrize("route,day", [("1", 38), ("2", 52)])
def test_pause_with_transit_goods_reload_and_take_cautious_route(route, day):
    sim = new_crossroads()
    play_opening(sim, _ctx(route, "99", ""))
    assert sim.elapsed_days == day
    choice, = sim.get_pending_adventure_choices()
    assert choice["character_id"] == "mira" and not sim.world.get_events_by_kind("adventure_road_repaired")
    owner = AssetRef("character", "mira")
    assert sim.world.assets.stocks[("moon_silver", owner, owner)] == 3
    restored = Simulator.from_dict(sim.to_dict())
    assert restored.get_pending_adventure_choices() == [choice]
    for game in [sim, restored]:
        assert game.resolve_adventure_choice(choice["adventure_id"], "proceed_cautiously")
        game.advance_days(76 - game.elapsed_days)
        assert len(game.world.get_events_by_kind("adventure_road_repaired")) == 1
        assert game.world.get_adventure_by_id(choice["adventure_id"]).outcome == "safe_return"
    assert sim.to_dict() == restored.to_dict()


@pytest.mark.parametrize("answers", [("1", "3"), ("2", "3"), ("3",)])
def test_retreat_or_wait_never_buys_a_road(answers):
    sim = new_crossroads()
    ctx = _ctx(*answers)
    play_opening(sim, ctx)
    assert not sim.world.get_events_by_kind("adventure_road_repaired")
    assert not any(c.kind == "borrowing" for c in sim.world.language_evolution_history)
    assert silver(sim) == 3
    assert sum(r.outcome == "stranded" for r in sim.world.completed_adventures) == 2
    if len(answers) == 2:
        assert tr("crossroads.returned", silver=3, site=sim.world.location_name(DEPOT)) in ctx.out.text
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_cli_opens_the_usual_results_and_returns_to_the_main_menu(monkeypatch, locale):
    previous = get_locale()
    ctx = _ctx("1", "")
    monkeypatch.setattr(sys, "argv", ["fantasy_simulator", "--crossroads", "--lang", locale])
    try:
        with pytest.raises(SystemExit) as exc:
            main(ctx)
        assert exc.value.code == 0
        assert get_locale() == locale
        for key in ("crossroads.title", "post_results", "main_menu"):
            assert tr(key) in ctx.out.text
        assert tr("crossroads.stop", days=8) in ctx.out.text
    finally:
        set_locale(previous)
