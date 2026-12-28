"""Consented private silver, a real reopening, and the people who use it."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from fantasy_simulator.adventure import AdventureRun
from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.adventure.roadwork import available_repairs
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.assets.roadwork import ROAD_SILVER
from fantasy_simulator.character import Character
from fantasy_simulator.i18n.engine import use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.terrain import RouteEdge
from fantasy_simulator.ui.screen_cargo import request_cargo_transport
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_cargo import cargo_world, depart, finish  # noqa: F401
from tests.test_adventure_routes import advance_due


@pytest.fixture
def closure(cargo_world):  # noqa: F811
    sim, hero = cargo_world
    sim.adventure_steps_per_year = 3
    sim.world.routes.append(RouteEdge("shortcut", "home", "destination"))
    closed = sim.world.apply_route_blocked_change("shortcut", True, recording=sim._world_change_recording())
    order, = available_repairs(sim.world, ["destination"])
    assert order.closure_event_id == closed.record_id
    return sim, hero, order


def send(sim, hero, order):
    return sim.start_cargo_transport(hero.char_id, order.destination, "moon_silver", ROAD_SILVER,
                                     source_kind="site", repair=order)


def arrive(sim, run):
    advance_due(sim, run)
    advance_due(sim, run)
    assert run.state == "exploring"


def silver(sim):
    return sum(quantity for (resource, _, _), quantity in sim.world.assets.stocks.items() if resource == "moon_silver")


def test_actual_reopening_is_atomic_and_shortens_return_after_load(closure):
    sim, hero, order = closure
    run = send(sim, hero, order)
    assert not available_repairs(sim.world, ["destination"])
    assert silver(sim) == 20
    arrive(sim, run)
    saved = deepcopy(sim.to_dict())
    restored = Simulator.from_dict(saved)
    restored.rng.random = lambda: 0.9
    other = restored.world.get_adventure_by_id(run.adventure_id)
    for game, trip in ((sim, run), (restored, other)):
        advance_due(game, trip)
        assert silver(game) == 17
        assert trip.itinerary.active_leg.route_id == "shortcut"
        assert trip.itinerary.arrival_tick - trip.itinerary.departure_tick == 7
        assert trip.objective.status == "completed"
        assert not game.world.routes[-1].blocked
        work, = game.world.get_events_by_kind("adventure_road_repaired")
        opened, = game.world.get_events_by_kind("route_reopened")
        assert opened.cause_event_ids == [work.record_id]
        assert opened.absolute_day == work.absolute_day == game.elapsed_days + 1
        assert work.render_params["repair"] == order.to_dict()
        assert game.world.assets.operations[f"cargo:{trip.adventure_id}:deliver"]["event_id"] == work.record_id
        assert "月銀" in render_event_record(work, "ja", game.world, strict=True)
        assert "moon silver" in render_event_record(work, "en", game.world, strict=True)
        finish(game, trip)
        crossing, = game.world.get_events_by_kind("adventure_repaired_crossing")
        assert crossing.render_params["days_saved"] == 14 and opened.record_id in crossing.cause_event_ids
        assert "この区間" in render_event_record(crossing, "ja", game.world, strict=True)
        assert "on this stretch" in render_event_record(crossing, "en", game.world, strict=True)
        assert silver(game) == 17
        assert Simulator.from_dict(game.to_dict()).to_dict() == game.to_dict()
    assert restored.to_dict() == sim.to_dict()


def test_travel_does_not_rebuild_the_full_report_index(closure, monkeypatch):
    sim, hero, order = closure
    run = send(sim, hero, order)

    def fail_signature(_records):
        raise AssertionError("A travel step should only look up the current repair and its evidence")

    with monkeypatch.context() as patch:
        patch.setattr("fantasy_simulator.world_event.index._event_signature", fail_signature)
        finish(sim, run)

    crossing, = sim.world.get_events_by_kind("adventure_repaired_crossing")
    assert crossing.render_params["route_id"] == "shortcut"


def test_reopening_failure_rolls_back_ledger_rng_route_and_effects(closure, monkeypatch):
    sim, hero, order = closure
    run = send(sim, hero, order)
    arrive(sim, run)
    sim.elapsed_days = run.schedule.next_step_tick - 1
    before = deepcopy(sim.to_dict())
    apply = sim.world.apply_route_blocked_change

    def fail_after_change(*args, **kwargs):
        assert apply(*args, **kwargs).kind == "route_reopened"
        assert silver(sim) == 17
        raise RuntimeError("failed after reopening")

    monkeypatch.setattr(sim.world, "apply_route_blocked_change", fail_after_change)
    with pytest.raises(RuntimeError, match="failed after reopening"):
        advance_due(sim, run)
    assert sim.world.routes[-1].blocked and sim.to_dict() == before
    assert run.state == "exploring" and hero.location_id == "destination"
    monkeypatch.setattr(sim.world, "apply_route_blocked_change", apply)
    finish(sim, run)
    assert silver(sim) == 17


@pytest.mark.parametrize("reclosed", [False, True])
def test_old_consent_cannot_reopen_a_different_closure(closure, reclosed):
    sim, hero, order = closure
    run = send(sim, hero, order)
    sim.world.apply_route_blocked_change("shortcut", False)
    if reclosed:
        sim.world.apply_route_blocked_change("shortcut", True)
    restored = Simulator.from_dict(sim.to_dict())
    trip = restored.world.get_adventure_by_id(run.adventure_id)
    finish(restored, trip)
    assert trip.objective.cargo.state == "returned" and trip.objective.status == "failed"
    assert restored.world.routes[-1].blocked is reclosed and silver(restored) == 20
    assert not restored.world.get_events_by_kind("adventure_road_repaired")
    assert len(restored.world.get_events_by_kind("adventure_repair_cancelled")) == 1
    with pytest.raises(ValueError, match="unavailable"):
        send(restored, restored.world.get_character_by_id(hero.char_id), order)


@pytest.mark.parametrize("locale,word", [("ja", "修復"), ("en", "Repair")])
def test_explicit_ui_authorization_or_blank_without_consequences(closure, locale, word):
    sim, _, order = closure
    answers = iter(["1", "3", "99", "", "1", "3", "1"])
    output = []
    ctx = SimpleNamespace(inp=SimpleNamespace(read_line=lambda _: next(answers), pause=lambda: None),
                          out=SimpleNamespace(print_line=output.append, print_warning=output.append))
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        assert not request_cargo_transport(sim, ctx)
        assert before == sim.to_dict()
        assert any(word in line and "21" in line and "7" in line for line in output)
        assert request_cargo_transport(sim, ctx)
    trip, = sim.world.active_adventures
    assert trip.objective.cargo.repair == order
    assert trip.objective.cargo.quantity == ROAD_SILVER


def test_ordinary_deposit_never_becomes_a_repair(closure):
    sim, hero, order = closure
    run = depart(sim, hero, ROAD_SILVER)
    payload = deepcopy(sim.to_dict())
    goal = payload["world"]["active_adventures"][0]["objective"]
    assert "repair" not in goal["cargo"]
    goal["cargo"]["repair"] = order.to_dict()
    goal["evidence_event_id"] = order.closure_event_id
    with pytest.raises(ValueError, match="authorization"):
        Simulator.from_dict(payload)
    finish(sim, run)
    stock = ("moon_silver", AssetRef("character", hero.char_id), AssetRef("site", "destination"))
    assert sim.world.assets.stocks[stock] == ROAD_SILVER
    assert sim.world.routes[-1].blocked and silver(sim) == 20


def test_exact_cost_and_unique_reservation_are_checked_before_loading(closure):
    sim, hero, order = closure
    helper = Character("Helper", 30, "Female", "Human", "Mage", char_id="helper", location_id="home")
    sim.world.add_character(helper)
    site = AssetRef("site", "home")
    sim.world.assets.transfer_stock("moon_silver", site, site, AssetRef("character", helper.char_id), site, 5,
                                    operation_id="share", tick=0)
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="exact silver"):
        sim.start_cargo_transport(hero.char_id, order.destination, "moon_silver", 2, source_kind="site", repair=order)
    assert sim.to_dict() == before
    send(sim, hero, order)
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="already assigned"):
        send(sim, helper, order)
    assert sim.to_dict() == before


def test_preexisting_closure_reconnects_an_island_without_claiming_days_saved(cargo_world):  # noqa: F811
    sim, hero = cargo_world
    sim.world.routes[-1].blocked = True
    order, = available_repairs(sim.world, ["waypoint"])
    assert order.closure_event_id is None
    run = send(sim, hero, order)
    finish(sim, run)
    assert "destination" in sim.world.reachable_location_ids("home")
    assert not sim.world.get_events_by_kind("adventure_repaired_crossing")
    finish(sim, depart(sim, hero, 1))
    crossing, = sim.world.get_events_by_kind("adventure_repaired_crossing")
    assert crossing.render_params["days_saved"] is None
    assert "only road" in render_event_record(crossing, "en", sim.world, strict=True)
    assert silver(Simulator.from_dict(sim.to_dict())) == 17


def test_receipts_still_required_after_trip_is_archived(closure):
    sim, hero, order = closure
    run = send(sim, hero, order)
    finish(sim, run)
    sim.world.year += 10
    compact_world_history(sim.world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                          completed_adventure_recent_years=0)
    payload = sim.to_dict()
    assert not sim.world.completed_adventures
    assert silver(Simulator.from_dict(payload)) == 17
    damaged = deepcopy(payload)
    damaged["world"]["assets"]["operations"][f"cargo:{run.adventure_id}:deliver"]["quantity"] = 4
    with pytest.raises(ValueError, match="private silver"):
        Simulator.from_dict(damaged)
    next(row for row in payload["world"]["event_records"] if row["kind"] == "adventure_started")[
        "render_params"].pop("repair")
    with pytest.raises(ValueError, match="authorization"):
        Simulator.from_dict(payload)


@pytest.mark.parametrize("other_reopening", [True, False])
def test_later_rescue_cites_only_the_repair_it_used(closure, other_reopening):
    sim, hero, order = closure
    run = send(sim, hero, order)
    finish(sim, run)
    if other_reopening:
        sim.world.apply_route_blocked_change("shortcut", True)
        sim.world.apply_route_blocked_change("shortcut", False)
    helper = Character("Healer", 30, "Female", "Human", "Mage", char_id="helper", location_id="home")
    patient = Character("Patient", 26, "Male", "Human", "Warrior", char_id="patient", location_id="destination",
                        residence_location_id="home", injury_status="serious")
    sim.world.add_character(helper)
    sim.world.add_character(patient)
    trip = AdventureRun(helper.char_id, helper.name, "home", "destination", sim.world.year, adventure_id="rescue",
                        objective=AdventureObjective("rescue", target_id=patient.char_id), summary_log=["rescue"])
    sim._commit_adventure_start(trip, [helper])
    finish(sim, trip)
    assert trip.objective.status == "completed" and patient.location_id == "home"
    crossings = [event for event in sim.world.get_events_by_kind("adventure_repaired_crossing")
                 if event.record_id in trip.related_event_ids]
    if other_reopening:
        assert not crossings
    else:
        crossing, = crossings
        assert crossing.primary_actor_id == helper.char_id and crossing.render_params["builder_id"] == hero.char_id
        assert crossing.render_params["days_saved"] == 14
        assert "Carrier" in render_event_record(crossing, "ja", sim.world, strict=True)
    assert silver(Simulator.from_dict(sim.to_dict())) == 17
    # The dispatch, outward crossing and return must still agree when an
    # old mission loses its intermediate log, even after repeated compaction.
    start_id = trip.related_event_ids[0]
    for _ in range(3):
        report = sim._record_world_event(
            "Later travel report", kind="adventure_travel", primary_actor_id=helper.char_id,
            render_params={"adventure_id": trip.adventure_id},
        )
        trip.related_event_ids.insert(-1, report.record_id)
    sim.world.year += 300
    for _ in range(2):
        compact_world_history(sim.world)
    restored = Simulator.from_dict(sim.to_dict())
    retained = restored.world.get_adventure_by_id(trip.adventure_id)
    assert retained.related_event_ids[0] == start_id
    if not other_reopening:
        assert crossing.record_id in retained.related_event_ids
