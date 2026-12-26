"""A closure is also actionable by the owner already on its isolated side."""

import json
from copy import deepcopy

import pytest

from fantasy_simulator.adventure.roadwork import available_repairs
from fantasy_simulator.app.service import FantasyAppService
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character import Character
from fantasy_simulator.i18n.engine import use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_travel import MAX_RETURN_WAIT_DAYS
from fantasy_simulator.ui.screen_adventures import _show_adventure_details, _show_adventure_summaries
from fantasy_simulator.ui.screen_cargo import request_cargo_transport
from fantasy_simulator.ui.screen_simulation import _live_adventure_status_line
from fantasy_simulator.ui.screen_watch import _journey
from fantasy_simulator.ui.ui_context import UIContext
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_cargo import cargo_world  # noqa: F401
from tests.test_road_repair import closure, silver  # noqa: F401
from tests.test_transport_plans import _advance_trips, _request, _strand_return_trip


def _isolated_worker(sim, remaining):
    trip = _strand_return_trip(sim)
    _advance_trips(sim, MAX_RETURN_WAIT_DAYS - 1 - remaining)
    worker = Character("Nia", 24, "Female", "Human", "Warrior", char_id="nia", location_id="destination")
    world = sim.world
    world.add_character(worker)
    site = AssetRef("site", worker.location_id)
    world.assets.seed_site(worker.location_id)
    world.assets.transfer_stock("moon_silver", site, site, AssetRef("character", worker.char_id), site, 3,
                                operation_id="share_local", tick=sim.elapsed_days)
    order, = available_repairs(world, [worker.location_id])
    return trip, worker, order


def test_forecast_distinguishes_preparation_from_a_fictitious_journey(closure):  # noqa: F811
    sim, hero, remote = closure
    order, = available_repairs(sim.world, [hero.location_id])
    api = FantasyAppService(sim)
    before = deepcopy(sim.to_dict())
    load, = api.handle_command({"command": "get_cargo_options"}).data["loads"]
    assert load["repairs"][0]["order"] == remote.to_dict()
    assert hero.location_id not in load["destinations"]
    onsite, = load["local_repairs"]
    request = _request(hero, order)
    assert api.handle_command(dict(request, command="estimate_cargo_transport")).data == onsite
    assert onsite["transport"] == {
        "route": ["home"], "outbound": 0, "handling": 1, "returning": 0,
        "preparation": 1, "cleanup": 1, "budget": 6,
    }
    assert onsite["opening_days"] == {"uninterrupted": 3, "press_on": 4, "proceed_cautiously": 5}
    for action in ("estimate_cargo_transport", "start_cargo_transport"):
        with pytest.raises(ValueError):
            api.handle_command(dict(request, command=action, repair=None))
    assert sim.to_dict() == before
    entry = api.handle_command(request).data
    job = sim.world.get_adventure_by_id(entry["adventure_id"])
    assert job.itinerary.active_leg is None and job.schedule.initial_provisions == 6
    assert not available_repairs(sim.world, ["home", "destination"])
    assert "home -> home" not in sim.get_adventure_summaries()[0]


@pytest.mark.parametrize("remaining, choice, opened, expected", [
    (3, None, 3, "safe_return"),
    (2, None, 3, "stranded"),
    (4, "press_on", 4, "safe_return"),
    (4, "proceed_cautiously", 5, "stranded"),
    (5, "proceed_cautiously", 5, "safe_return"),
    (6, "retreat", None, "stranded"),
])
def test_return_deadline_by_local_choice(cargo_world, monkeypatch, remaining, choice, opened, expected):  # noqa: F811
    sim, _ = cargo_world
    trip, worker, order = _isolated_worker(sim, remaining)
    forecast = sim.preview_road_repair(worker, order)
    waiting, = forecast.waiting
    before, start = silver(sim), sim.elapsed_days
    job = sim.start_cargo_transport(worker.char_id, worker.location_id, "moon_silver", 3,
                                    source_kind="site", repair=order)
    if choice:
        monkeypatch.setattr(sim.rng, "random", lambda: 0.1)
    _advance_trips(sim, 2)
    assert bool(job.pending_choice) == bool(choice)
    restored = Simulator.from_dict(json.loads(json.dumps(sim.to_dict())))
    for game in (sim, restored):
        monkeypatch.setattr(game.rng, "random", lambda: 0.9)
        if choice:
            assert game.resolve_adventure_choice(job.adventure_id, choice)
        _advance_trips(game, 10)
        work = game.world.get_adventure_by_id(job.adventure_id)
        traveler = game.world.get_adventure_by_id(trip.adventure_id)
        assert traveler.outcome == expected
        assert work.is_resolved and game.world.get_character_by_id(worker.char_id).location_id == worker.location_id
        assert silver(game) == before - (3 if opened else 0)
        events = game.world.get_events_by_kind("adventure_road_repaired")
        if opened:
            assert len(events) == 1 and events[0].absolute_day == start + forecast.opening_day(choice) == start + opened
            assert work.schedule.last_tick == start + opened + 1
            home = traveler.schedule.last_tick - start if expected == "safe_return" else None
            assert waiting.home_day(opened) == home
        else:
            assert not events and work.objective.cargo.state == "returned"
    assert restored.to_dict() == sim.to_dict()


@pytest.mark.parametrize("locale, label, forbidden", [("ja", "現地工事", "往路"), ("en", "On-site", "outbound")])
def test_local_work_when_no_other_site_is_reachable(cargo_world, locale, label, forbidden):  # noqa: F811
    sim, hero = cargo_world
    _, worker, order = _isolated_worker(sim, 5)
    owners = FantasyAppService(sim).handle_command({"command": "get_cargo_options"}).data["loads"]
    index = next(i for i, load in enumerate(owners, 1) if load["carrier_id"] == worker.char_id)
    assert not owners[index - 1]["destinations"]
    assert hero.location_id != worker.location_id
    out = RecordingRenderBackend()
    ctx = UIContext(inp=ScriptedInputBackend(answers=[str(index), "1", "", str(index), "1", "1"]), out=out)
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        assert not request_cargo_transport(sim, ctx)
        assert sim.to_dict() == before
        assert request_cargo_transport(sim, ctx)
    assert any(label in line for line in out.lines)
    assert not any(forbidden in line for line in out.lines)
    job = sim.world.active_adventures[-1]
    assert job.origin == job.destination == worker.location_id and job.objective.cargo.repair == order


@pytest.mark.parametrize("source", ["character", "site"])
@pytest.mark.parametrize("cancel", ["retreat", "reopened", "reclosed"])
def test_unspent_silver_stays_with_its_original_holder(closure, source, cancel, monkeypatch):  # noqa: F811
    sim, hero, remote = closure
    site, owner = AssetRef("site", hero.location_id), AssetRef("character", hero.char_id)
    if source == "character":
        sim.world.assets.transfer_stock("moon_silver", owner, site, owner, owner, 5, operation_id="carry", tick=0)
    before = dict(sim.world.assets.stocks)
    order, = available_repairs(sim.world, ["home"])
    run = sim.start_cargo_transport(hero.char_id, "home", "moon_silver", 3, source_kind=source, repair=order)
    with pytest.raises(ValueError, match="Unavailable"):
        sim.preview_road_repair(hero, remote)
    monkeypatch.setattr(sim.rng, "random", lambda: 0.1)
    _advance_trips(sim, 2)
    assert run.pending_choice
    if cancel == "retreat":
        assert sim.resolve_adventure_choice(run.adventure_id, "retreat")
    else:
        sim.world.apply_route_blocked_change("shortcut", False, recording=sim._world_change_recording())
        if cancel == "reclosed":
            sim.world.apply_route_blocked_change("shortcut", True, recording=sim._world_change_recording())
    restored = Simulator.from_dict(json.loads(json.dumps(sim.to_dict())))
    _advance_trips(restored, 6)
    job = restored.world.get_adventure_by_id(run.adventure_id)
    assert job.outcome == "retreat" and job.objective.cargo.state == "returned"
    assert restored.world.assets.stocks == before
    assert not restored.world.get_events_by_kind("adventure_road_repaired")
    assert len(restored.world.get_events_by_kind("adventure_repair_cancelled")) == int(cancel != "retreat")
    restored = Simulator.from_dict(restored.to_dict())
    if cancel == "reclosed":
        current, = available_repairs(restored.world, ["home"])
        assert current != order
        with pytest.raises(ValueError, match="unavailable"):
            restored.start_cargo_transport(hero.char_id, "home", "moon_silver", 3, source_kind=source, repair=order)


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize("field, wrong", [("location_id", "waypoint"), ("adventure_id", "wrong"), ("quantity", 2)])
def test_authorization_must_match_dispatch_even_after_pruning(closure, archived, field, wrong):  # noqa: F811
    sim, hero, _ = closure
    order, = available_repairs(sim.world, ["home"])
    run = sim.start_cargo_transport(hero.char_id, "home", "moon_silver", 3, source_kind="site", repair=order)
    load = sim.world.assets.operations[f"cargo:{run.adventure_id}:load"]
    if archived:
        _advance_trips(sim, 5)
        compact_world_history(sim.world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
        assert run.is_resolved and not sim.world.completed_adventures
    payload = deepcopy(sim.to_dict())
    data = next(row for row in payload["world"]["event_records"] if row["record_id"] == load["event_id"])
    start = sim.world.get_event_by_id(load["event_id"])
    if field == "location_id":
        data[field] = start.location_id = wrong
    else:
        data["render_params"][field] = start.render_params[field] = wrong
    with pytest.raises(ValueError):
        sim.to_dict()
    with pytest.raises(ValueError):
        Simulator.from_dict(payload)


@pytest.mark.parametrize("locale, label, travel", [
    ("ja", "現地工事", ("home -> home", "出発", "帰還", "帰路", "到着", "発ち", "輸送中")),
    ("en", "On-site", ("home -> home", "left home", "returned", "reached home", "in transit", "traveling")),
])
def test_worksite_logs_never_describe_a_journey(closure, locale, label, travel, monkeypatch):  # noqa: F811
    sim, hero, _ = closure
    order, = available_repairs(sim.world, ["home"])
    monkeypatch.setattr(sim.rng, "random", lambda: 0.1)
    with use_locale(locale):
        job = sim.start_cargo_transport(hero.char_id, "home", "moon_silver", 3, source_kind="site", repair=order)
        out = RecordingRenderBackend()
        ctx = UIContext(inp=ScriptedInputBackend(answers=["1"]), out=out)
        _show_adventure_summaries(sim, ctx)
        _show_adventure_details(sim, ctx)
        lines = [_journey(sim.world, job), _live_adventure_status_line(sim, job), *sim.get_adventure_summaries()]
        assert all(label in line for line in lines)
        _advance_trips(sim, 2)
        choice, = sim.get_pending_adventure_choices()
        assert choice["option_estimates"]["retreat"]["action"] == "cleanup"
        assert label in choice["worksite"]
        assert sim.resolve_adventure_choice(job.adventure_id, "press_on")
        monkeypatch.setattr(sim.rng, "random", lambda: 0.9)
        _advance_trips(sim, 2)
        lines.extend(sim.get_adventure_summaries())
        _advance_trips(sim, 1)
        assert job.is_resolved
        lines.extend([*out.lines, choice["prompt"], *choice["option_effects"].values()])
        lines.extend(job.summary_log + job.detail_log)
        facts = [sim.world.get_event_by_id(key) for key in job.related_event_ids]
        lines.extend(render_event_record(row, locale, sim.world, strict=True) for row in facts)
        assert not any(word in text for text in lines for word in travel), lines
        assert all("local_repair_" not in text for text in lines)
