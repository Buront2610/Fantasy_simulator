"""The app and the CLI must quote the consequences of the same real dispatch."""

import json
from copy import deepcopy

import pytest

from fantasy_simulator.adventure.roadwork import available_repairs
from fantasy_simulator.app.service import FantasyAppService
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character import Character
from fantasy_simulator.i18n.engine import use_locale, tr
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_travel import MAX_RETURN_WAIT_DAYS
from fantasy_simulator.ui.screen_cargo import repair_lines, request_cargo_transport
from fantasy_simulator.ui.ui_context import UIContext
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_cargo import cargo_world, finish  # noqa: F401
from tests.test_adventure_routes import advance_due
from tests.test_road_repair import closure  # noqa: F401


def _request(hero, order):
    return {"command": "start_cargo_transport", "carrier_id": hero.char_id, "destination": order.destination,
            "resource": "moon_silver", "source_kind": "site", "quantity": 3, "repair": order.to_dict()}


def test_json_forecast_matches_real_return_without_spending_or_sampling(closure):  # noqa: F811
    sim, hero, order = closure
    before = deepcopy(sim.to_dict())
    app = FantasyAppService(sim)
    load, = json.loads(json.dumps(app.handle_command({"command": "get_cargo_options"}).data))["loads"]
    assert (load["carrier_id"], load["resource"], load["source_kind"]) == ("carrier", "moon_silver", "site")
    assert load["destinations"] == ["destination", "waypoint"]
    repair, = load["repairs"]
    assert repair["quantity"] == 3 and repair["order"] == order.to_dict()
    assert (repair["direct"], repair["detour"], repair["waiting"]) == (7, 21, [])
    command = {"command": "estimate_cargo_transport", "carrier_id": hero.char_id, "destination": "destination"}
    estimate = app.handle_command(command).data["transport"]
    assert estimate == {"route": ["home", "waypoint", "destination"], "outbound": 21, "handling": 1,
                        "returning": 21, "budget": 46}
    assert repair == app.handle_command(dict(command, repair=repair["order"])).data
    assert repair["transport"] == dict(estimate, returning=7)
    assert sim.to_dict() == before
    result = app.handle_command(_request(hero, order))
    run = sim.world.get_adventure_by_id(result.data["adventure_id"])
    assert run.schedule.initial_provisions == 46
    assert app.handle_command({"command": "get_cargo_options"}).data["loads"] == []
    finish(sim, run)
    assert run.outcome == "safe_return" and run.schedule.last_tick - 1 == 29


@pytest.mark.parametrize("change", [
    {"quantity": True}, {"quantity": 2}, {"repair": {"route_id": "shortcut"}}, {"destination": "waypoint"},
    {"carrier_id": "absent"}, {"reapir": None}, {"repair": False},
])
def test_bad_dispatch_preserves_inventory_clock_and_rng(closure, change):  # noqa: F811
    sim, hero, order = closure
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError):
        FantasyAppService(sim).handle_command({**_request(hero, order), **change})
    assert sim.to_dict() == before


def test_cannot_confirm_a_quote_against_a_new_closure(closure):  # noqa: F811
    sim, hero, order = closure
    for blocked in (False, True):
        sim.world.apply_route_blocked_change(order.route_id, blocked, recording=sim._world_change_recording())
    before = deepcopy(sim.to_dict())
    for command in ("estimate_cargo_transport", "start_cargo_transport"):
        with pytest.raises(ValueError):
            FantasyAppService(sim).handle_command(dict(_request(hero, order), command=command))
    assert sim.to_dict() == before


@pytest.mark.parametrize("rate", [0, -1])
def test_paused_adventures_cannot_trap_a_carrier_or_start_new_parties(closure, rate, monkeypatch):  # noqa: F811
    sim, hero, order = closure
    sim.adventure_steps_per_year = rate
    before = deepcopy(sim.to_dict())
    app = FantasyAppService(sim)
    assert app.handle_command({"command": "get_cargo_options"}).data == {"loads": [], "disabled": True}
    for command in ("estimate_cargo_transport", "start_cargo_transport"):
        with pytest.raises(ValueError, match="disabled"):
            app.handle_command(dict(_request(hero, order), command=command))
    for lang in ("ja", "en"):
        with use_locale(lang):
            ctx = UIContext(inp=ScriptedInputBackend(answers=[]), out=RecordingRenderBackend())
            assert not request_cargo_transport(sim, ctx)
            assert tr("cargo.paused") in ctx.out.text
    assert sim.to_dict() == before
    with monkeypatch.context() as patch:
        patch.setattr(sim, "_maybe_start_adventure", lambda **kw: pytest.fail("Unexpected departure"))
        sim.advance_days(2)
    assert not sim.world.active_adventures
    sim.adventure_steps_per_year = 3
    assert app.handle_command(_request(hero, order)).data["adventure_id"]


def _strand_return_trip(sim):
    other = Character("Tess", 25, "Female", "Human", "Warrior", char_id="tess", location_id="waypoint")
    world = sim.world
    world.add_character(other)
    owner, site = AssetRef("character", other.char_id), AssetRef("site", other.location_id)
    world.assets.seed_site(other.location_id)
    world.assets.transfer_stock("monster_trophy", site, site, owner, site, 1, operation_id="share", tick=0)
    run = sim.start_cargo_transport(other.char_id, "destination", "monster_trophy", 1, source_kind="site")
    advance_due(sim, run)
    advance_due(sim, run)
    assert run.state == "returning"
    world.apply_route_blocked_change("wd", True, recording=sim._world_change_recording())
    advance_due(sim, run)
    assert run.itinerary.waiting_for_route
    sim.elapsed_days += 1
    return run


def _advance_trips(sim, days):
    for _ in range(days):
        sim._advance_scheduled_adventures()
        sim.elapsed_days += 1


@pytest.mark.parametrize("remaining, expected, ja, en", [
    (2, "stranded", "間に合わない", "unlikely"),
    (3, "safe_return", "間に合う", "in time"),
])
def test_cutoff_day_uses_existing_party_priority(cargo_world, remaining, expected, ja, en):  # noqa: F811
    sim, hero = cargo_world
    trip = _strand_return_trip(sim)
    _advance_trips(sim, MAX_RETURN_WAIT_DAYS - 1 - remaining)
    order, = available_repairs(sim.world, ["waypoint"])
    before = deepcopy(sim.to_dict())
    forecast = sim.preview_road_repair(hero, order)
    waiting, = forecast.waiting
    assert waiting.days_left == remaining and waiting.in_time == (expected == "safe_return")
    assert forecast.opening_day() == 3
    assert waiting.home_day(3) == (4 + waiting.return_days if remaining == 3 else None)
    assert waiting.home_day(forecast.opening_day("press_on")) is None
    assert waiting.home_day(forecast.opening_day("proceed_cautiously")) is None
    with pytest.raises(ValueError):
        forecast.opening_day("retreat")
    assert waiting.adventure_id == trip.adventure_id and waiting.name == "Tess"
    assert forecast.detour is None
    for locale, fragment in (("ja", ja), ("en", en)):
        with use_locale(locale):
            line = repair_lines(sim.world, forecast)[1]
            assert fragment in line and waiting.name in line
    assert before == sim.to_dict()
    sim.start_cargo_transport(hero.char_id, "waypoint", "moon_silver", 3, source_kind="site", repair=order)
    _advance_trips(sim, 9)
    assert trip.outcome == expected
    assert sim.world.get_character_by_id("tess").location_id == ("waypoint" if remaining == 3 else "destination")
    assert Simulator.from_dict(sim.to_dict()).world.get_adventure_by_id(trip.adventure_id).outcome == expected
