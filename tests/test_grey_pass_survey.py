"""The inscription names a gate. Only the traveller can say how they reached the pass."""

from copy import deepcopy
from random import Random

import pytest

from fantasy_simulator.adventure import CHOICE_PROCEED_CAUTIOUSLY
from fantasy_simulator.adventure.roadwork import available_repairs
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.exploration import exploration_leaders, exploration_options, start_exploration
from fantasy_simulator.app.inscription_studies import departure_surveys, study_inscription, study_options
from fantasy_simulator.app.watch import advance_until_watch
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.events import EventSystem
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.inscription_presenter import lesson_word
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.inscriptions import inscribe_new_caches, reading_for
from tests.test_adventure_decisions import _ctx


def _find(road, rank):
    sim = Simulator(_build_default_world(12, 1), seed=1003, world_changes_per_year=1)
    sim.world.apply_route_blocked_change(road, True, recording=sim._world_change_recording())
    return _to_pass(sim, rank)


def _to_pass(sim, rank):
    plan = [p for a in exploration_leaders(sim) for p in exploration_options(sim, a.char_id)
            if p.destination == "loc_the_grey_pass"][rank]
    run = start_exploration(sim, plan, "lore_fragment")
    sim.advance_until_decision(120)
    assert sim.resolve_adventure_choice(run.adventure_id, CHOICE_PROCEED_CAUTIOUSLY)
    advance_until_watch(sim, 180)
    assert run.state == "returning" and run.itinerary.departure_tick == sim.elapsed_days
    return sim


@pytest.fixture(scope="module")
def detour():
    return _find("route_001", 0).to_dict()


@pytest.fixture
def sim(detour):
    return Simulator.from_dict(deepcopy(detour))


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_the_old_gate_the_last_hop_and_todays_closure_are_three_distinct_claims(sim, locale):
    world = sim.world
    option, = departure_surveys(sim)
    assert option.clue_root == "gate" and "gate" in option.reading.words
    assert option.survey.route_id == "route_001" and option.survey.destination == "loc_frostpeak_summit"
    arrival = world.get_event_by_id(option.arrival_id)
    via = world.get_event_by_id(option.approach_id)
    closure = world.get_event_by_id(option.survey.closure_event_id)
    assert arrival.cause_event_ids == [via.record_id]
    assert via.kind == "adventure_travel" and via.location_id == "loc_ashenvale"
    assert via.absolute_day < arrival.absolute_day and closure.absolute_day < arrival.absolute_day
    with use_locale(locale):
        expected = tr("study.gate_clue", word=lesson_word(option.reading, "gate"),
                      via=world.location_name(via.location_id), year=arrival.year, month=arrival.month, day=arrival.day,
                      closed_year=closure.year, closed_month=closure.month, closed_day=closure.day)
        before = deepcopy(sim.to_dict())
        ctx = _ctx("")
        assert not show_studies(sim, ctx)
        assert expected in ctx.out.text and world.location_name(option.survey.destination) in ctx.out.text
        assert sim.to_dict() == before
        day = sim.elapsed_days
        note = study_inscription(sim, option)
        assert note.cause_event_ids[-3:] == [closure.record_id, arrival.record_id, via.record_id]
        assert sim.elapsed_days == day + 1 and not departure_surveys(sim)
        assert world.get_event_by_id(closure.record_id).kind == "route_blocked"
        world.apply_route_blocked_change("route_001", False, recording=sim._world_change_recording())
        sim.advance_days(100)
        compact_world_history(world, max_event_records=1, max_completed_adventures=0, recent_years=-1,
                              completed_adventure_recent_years=-1)
        restored = Simulator.from_dict(sim.to_dict())
        assert restored.to_dict() == sim.to_dict()
        ctx = _ctx("")
        assert not show_studies(restored, ctx)
        assert expected in ctx.out.text


def test_the_first_verified_crossing_is_still_the_readers_last_stop():
    sim = Simulator(_build_default_world(12, 1), seed=1005, world_changes_per_year=1)
    world = sim.world
    for road in ("route_001", "route_010"):
        world.apply_route_blocked_change(road, True, recording=sim._world_change_recording())
    worker = world.get_character_by_id("dc2574bd")
    worker.location_id = "loc_ashenvale"
    site = AssetRef("site", worker.location_id)
    draft = deepcopy(world.assets)
    draft.seed_site(worker.location_id)
    inscribe_new_caches(world, draft)
    world.assets = draft
    world.assets.transfer_stock("moon_silver", site, site, AssetRef("character", worker.char_id), site, 3,
                                operation_id="local-share", tick=sim.elapsed_days)
    order, = available_repairs(world, [worker.location_id])
    job = sim.start_cargo_transport(worker.char_id, worker.location_id, "moon_silver", 3, source_kind="site",
                                    repair=order)
    sim.advance_days(8)
    assert job.objective.cargo.state == "delivered"
    _to_pass(sim, 0)
    option, = departure_surveys(sim)
    via = world.get_event_by_id(option.approach_id)
    assert via.kind == "adventure_repaired_crossing" and via.location_id == "loc_ashenvale"
    assert via.render_params["route_id"] == "route_010" and option.survey.route_id == "route_001"
    note = study_inscription(sim, option)
    sim.advance_days(120)
    compact_world_history(world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
    loaded = Simulator.from_dict(sim.to_dict())
    assert loaded.world.get_event_by_id(note.record_id).cause_event_ids[-1] == via.record_id
    assert loaded.to_dict() == sim.to_dict()


def test_direct_approach_and_public_command_both_require_the_same_origin():
    game = _find("route_003", -1)
    app = FantasyAppService(game)
    query = {"command": "get_inscription_studies"}
    option, = app.handle_command(query).data["options"]
    start = game.world.get_event_by_id(option["approach_id"])
    assert start.kind == "adventure_started" and start.location_id == "loc_frostpeak_summit"
    before = deepcopy(game.to_dict())
    forged = dict(option, approach_id=option["arrival_id"])
    with pytest.raises(ValueError, match="study option"):
        app.handle_command({"command": "study_inscription", "option": forged})
    assert game.to_dict() == before
    assert app.handle_command({"command": "study_inscription", "option": option}).data["days_advanced"] == 1
    note, = app.handle_command(query).data["notes"]
    assert note["approach_id"] == start.record_id and note["causes"][-1] == start.record_id


def test_recognizing_only_close_does_not_turn_a_gate_into_a_road():
    game = _find("route_001", 1)
    world = game.world
    item = world.assets.artifacts["artifact:loc_the_grey_pass:lore"]
    reading = reading_for(world, item, world.get_character_by_id(item.custodian.reference_id))
    assert reading.text.frame_key == "gate_closed" and reading.words == {"close"}
    assert not departure_surveys(game)


@pytest.mark.parametrize("change", ["private", "missing_cause", "earlier_leg", "other_trip", "reopened"])
def test_the_gate_is_not_a_shortcut_around_missing_evidence(sim, change):
    world = sim.world
    option, = departure_surveys(sim)
    arrival = world.get_event_by_id(option.arrival_id)
    if change == "private":
        world.get_event_by_id(option.survey.closure_event_id).visibility = "private"
    elif change == "missing_cause":
        arrival.cause_event_ids.clear()
    elif change == "earlier_leg":
        arrival.cause_event_ids[:] = world.get_event_by_id(option.approach_id).cause_event_ids
    elif change == "other_trip":
        for record in (arrival, world.get_event_by_id(option.approach_id)):
            record.render_params["adventure_id"] = "an earlier expedition by the same reader"
    else:
        world.apply_route_blocked_change(option.survey.route_id, False, recording=sim._world_change_recording())
    assert not departure_surveys(sim)
    day = sim.elapsed_days
    with pytest.raises(ValueError, match="no longer available"):
        study_inscription(sim, option)
    assert sim.elapsed_days == day


@pytest.mark.parametrize("change", [
    "other_trip", "other_reader", "later", "wrong_step", "same_place", "wrong_id", "stripped",
    "no_clue", "no_gate", "extra_cause", "late_report", "private", "wrong_expedition",
])
def test_loaded_surveys_must_still_prove_the_gate_the_approach_and_the_closure(sim, change):
    option, = departure_surveys(sim)
    note = study_inscription(sim, option)
    data = sim.to_dict()
    records = data["world"]["event_records"]
    by_id = {e["record_id"]: e for e in records}
    arrival, via = by_id[option.arrival_id], by_id[option.approach_id]
    stored = by_id[note.record_id]
    params = stored["render_params"]
    if change == "other_trip":
        via["render_params"]["adventure_id"] = "another"
    elif change == "wrong_expedition":
        via["render_params"]["adventure_id"] = arrival["render_params"]["adventure_id"] = "an older visit"
    elif change == "other_reader":
        via["primary_actor_id"] = next(c.char_id for c in sim.world.characters if c.char_id != option.reader_id)
    elif change == "later":
        via["absolute_day"] = arrival["absolute_day"] + 1
    elif change == "wrong_step":
        via["render_params"]["step"] = True
    elif change == "same_place":
        via["location_id"] = arrival["location_id"]
    elif change == "wrong_id":
        params["approach_id"] = stored["cause_event_ids"][-1] = via["cause_event_ids"][0]
    elif change == "stripped":
        del params["approach_id"], params["arrival_id"], params["clue_root"]
        del stored["cause_event_ids"][-2:]
    elif change == "no_clue":
        del params["approach_id"]
    elif change == "no_gate":
        params["proficiency"] = 40
        params["words"] = ["close"]
        params["clue_root"] = "close"
    elif change == "extra_cause":
        stored["cause_event_ids"].append(via["cause_event_ids"][0])
    elif change == "late_report":
        records.remove(via)
        records.insert(records.index(arrival) + 1, via)
    else:
        by_id[option.survey.closure_event_id]["visibility"] = "private"
    with pytest.raises(ValueError, match="approach|clue|evidence|closure"):
        Simulator.from_dict(data)


def test_both_ends_of_a_cited_approach_survive_an_overflow_after_the_trip_expires(sim):
    option, = departure_surveys(sim)
    note = study_inscription(sim, option)
    sim.advance_days(100)
    world = sim.world
    compact_world_history(world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
    assert not world.completed_adventures
    world.MAX_EVENT_RECORDS = 1
    sim._record_world_event("news", kind="meeting")
    sim._record_world_event("more news", kind="meeting")
    loaded = Simulator.from_dict(sim.to_dict())
    assert all(loaded.world.get_event_by_id(key) for key in note.cause_event_ids)
    assert loaded.to_dict() == sim.to_dict()


def test_ordinary_journey_already_contains_both_endpoints_and_needs_no_second_cause(sim):
    original, = departure_surveys(sim)
    sim.advance_days(100)
    world = sim.world
    reader = world.get_character_by_id(original.reader_id)
    assert not reader.active_adventure_id
    reader.location_id = "loc_ashenvale"
    result = EventSystem().event_journey(reader, world, rng=Random(5))
    assert reader.location_id == original.site_id
    trip = sim._record_event(result, location_id=reader.location_id)
    option, = [o for o in study_options(sim) if o.survey and o.reader_id == reader.char_id]
    assert option.arrival_id == trip.record_id and "approach_id" not in option.to_dict()
    ctx = _ctx("")
    assert not show_studies(sim, ctx)
    assert world.location_name("loc_ashenvale") in ctx.out.text
    note = study_inscription(sim, option)
    assert note.cause_event_ids[-1] == trip.record_id and note.cause_event_ids.count(trip.record_id) == 1
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()
