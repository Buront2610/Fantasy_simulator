"""A requested copy crosses the roads twice, and is only useful at home once it returns."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app.archaeology import preview, study
from fantasy_simulator.app.manuscripts import copy_trips, fetch_translation, prospects
from fantasy_simulator.chronicles.archive import Archive, citation
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_travel import MAX_RETURN_WAIT_DAYS
from fantasy_simulator.ui.chronicle_copyists import choose_trip
from fantasy_simulator.ui.screen_chronicles import _menu
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_circulation import journey, two_desks


def expedition(seed=2):
    sim, note, key, author, reader = two_desks()
    assert not copy_trips(sim, citation(note))  # Trips are disabled for the fixture.
    sim.adventure_steps_per_year = 36
    sim.rng.seed(seed)
    trip, = copy_trips(sim, citation(note))
    assert trip.reader == reader.char_id
    return sim, trip, key, author


def test_issuing_an_order_does_not_lend_the_book_and_the_copy_survives_a_save_on_the_road():
    sim, trip, key, _ = expedition()
    before = deepcopy(sim.to_dict())
    archive = Archive.current(sim.world)
    lead, = prospects(sim, archive, trip)
    assert (lead.text, lead.reader, lead.method) == (key, trip.reader, "parallel")
    assert sim.to_dict() == before
    assert preview(sim, key, trip.reader).method == "trace"
    run = fetch_translation(sim, trip)
    assert not copy_trips(sim, trip.text)
    assert sim.advance_until_decision(trip.travel.objective_day) == trip.travel.objective_day
    assert run.state == "returning" and run.objective.status == "completed"
    assert trip.publication not in Archive.current(sim.world).shelves.get(trip.home, {})
    pickup, = sim.world.get_events_by_kind("manuscript_copied")
    assert pickup.location_id == trip.library and trip.edition in pickup.cause_event_ids
    game = Simulator.from_dict(deepcopy(sim.to_dict()))
    for s in (sim, game):
        s.advance_until_decision(trip.travel.returning - 1)
        assert trip.publication not in Archive.current(s.world).shelves.get(trip.home, {})
        s.advance_until_decision(1)
        archive = Archive.current(s.world)
        delivery = archive.shelves[trip.home][trip.publication]
        assert delivery.location_id == trip.home and delivery.kind == "adventure_study_returned"
        assert delivery.render_params["manuscript"]["transcription"] == pickup.record_id
        assert archive.itinerary(delivery.record_id) == [delivery]
        assert not copy_trips(s, trip.text)
        reading = preview(s, key, trip.reader)
        assert reading.method == "parallel" and reading.deliveries == {trip.publication: delivery.record_id}
        note = study(s, key, trip.reader)
        assert note.render_params["chronicle"]["published"] and delivery.record_id in note.cause_event_ids
    assert game.to_dict() == sim.to_dict()
    game.world.year += 300
    compact_world_history(game.world, max_completed_adventures=0, completed_adventure_recent_years=0,
                          max_event_records=1, recent_years=0)
    assert game.world.get_event_by_id(pickup.record_id)
    assert Simulator.from_dict(game.to_dict()).to_dict() == game.to_dict()


def test_retreat_does_not_make_an_edition_available_and_another_person_can_try_again():
    sim, trip, key, _ = expedition(seed=1)
    run = fetch_translation(sim, trip)
    assert sim.advance_until_decision(30) == 1 + trip.travel.outbound
    assert run.pending_choice and not copy_trips(sim, trip.text)
    sim = Simulator.from_dict(sim.to_dict())
    assert sim.resolve_adventure_choice(run.adventure_id, "retreat")
    sim.advance_until_decision(trip.travel.returning + 1)
    assert not sim.world.get_events_by_kind("manuscript_copied")
    assert not Archive.current(sim.world).copies
    assert preview(sim, key, trip.reader).method == "trace"
    assert copy_trips(sim, trip.text)
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


def test_an_earlier_messenger_wins_the_race_and_the_library_keeps_the_first_witness():
    sim, trip, key, author = expedition()
    fetch_translation(sim, trip)
    sim.advance_until_decision(trip.travel.objective_day)
    first = journey(sim, author, trip.home)
    sim.advance_until_decision(trip.travel.returning)
    archive = Archive.current(sim.world)
    assert len(archive.copies) == 2 and archive.shelves[trip.home][trip.publication] == first
    assert preview(sim, key, trip.reader).deliveries == {trip.publication: first.record_id}
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()
    state = sim.to_dict()
    messenger = next(e for e in state["world"]["event_records"] if e["record_id"] == first.record_id)
    messenger["render_params"]["copy_request"] = {}
    with pytest.raises(ValueError):
        Simulator.from_dict(state)


@pytest.mark.parametrize("road", ["detour", "reopen", "cut"])
def test_a_copied_book_is_still_on_the_wrong_side_of_a_blocked_road(road):
    sim, trip, _, _ = expedition()
    run = fetch_translation(sim, trip)
    sim.advance_until_decision(trip.travel.objective_day)
    for link in sim.world.get_routes_for_site(trip.home):
        if road != "detour" or link.other_end(trip.home) == trip.library:
            link.blocked = True
    sim.advance_until_decision(trip.travel.returning)
    assert run.state == "returning" and run.itinerary.waiting_for_route == (road != "detour")
    assert trip.publication not in Archive.current(sim.world).shelves.get(trip.home, {})
    sim = Simulator.from_dict(sim.to_dict())
    if road == "reopen":
        for link in sim.world.get_routes_for_site(trip.home):
            link.blocked = False
    sim.advance_until_decision(MAX_RETURN_WAIT_DAYS)
    run = sim.world.get_adventure_by_id(run.adventure_id)
    assert run.outcome == ("stranded" if road == "cut" else "safe_return")
    assert (trip.publication in Archive.current(sim.world).shelves.get(trip.home, {})) == (road != "cut")
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


def test_a_closed_road_and_changed_source_cancel_a_quote_without_touching_the_world_or_random_state():
    sim, trip, key, _ = expedition()
    assert not copy_trips(sim, key)
    before = deepcopy(sim.to_dict())
    for stale in (replace(trip, edition="fake"), replace(trip, reader="nobody"), replace(trip, day=trip.day + 1)):
        with pytest.raises(ValueError):
            fetch_translation(sim, stale)
    assert before == sim.to_dict()
    for road in sim.world.get_routes_for_site(trip.home):
        road.blocked = True
    assert not copy_trips(sim, trip.text)
    with pytest.raises(ValueError):
        fetch_translation(sim, trip)


@pytest.mark.parametrize("locale", ["en", "ja"])
def test_preview_cancels_cleanly_and_each_stage_is_readable_in_the_players_language(locale):
    sim, trip, key, _ = expedition()
    archive = Archive.current(sim.world)
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        ctx = _ctx("1", "")
        assert not choose_trip(sim, ctx, archive, trip.text)
        assert tr("chronicle.method.parallel") in ctx.out.text
        assert sim.world.location_name(key.site_id) in ctx.out.text and sim.to_dict() == before
        assert choose_trip(sim, _ctx("1", "1"), archive, trip.text)
        ctx = _ctx("")
        _menu(sim, ctx, archive)
        assert tr("chronicle.watch") in ctx.out.text
        sim.advance_until_decision(trip.travel.completion_day)
        events = [e for e in sim.world.event_records if e.summary_key and "manuscript" in e.summary_key]
        assert len(events) == 3
        for event in events:
            text = render_event_record(event, world=sim.world, locale=locale, strict=True)
            assert sim.world.location_name(trip.library) in text and event.summary_key not in text


@pytest.mark.parametrize("damage", ["order", "reader", "pickup", "site", "date", "copy", "source", "link", "run"])
def test_a_forged_copy_trip_cannot_teach_a_reader(damage):
    sim, trip, _, _ = expedition()
    fetch_translation(sim, trip)
    sim.advance_until_decision(trip.travel.completion_day)
    state = sim.to_dict()
    world = state["world"]
    order, pickup, home = [row for row in world["event_records"] if "manuscript" in (row.get("summary_key") or "")]
    if damage == "order":
        order["render_params"]["copy_request"]["source"] = "no such edition"
    elif damage == "reader":
        pickup["primary_actor_id"] = sim.world.characters[0].char_id
    elif damage == "pickup":
        pickup["render_params"]["copy_request"]["library"] = trip.home
    elif damage == "site":
        home["location_id"] = trip.library
    elif damage == "date":
        home["absolute_day"] = pickup["absolute_day"]
    elif damage == "copy":
        home["render_params"]["manuscript"]["transcription"] = order["record_id"]
    elif damage == "source":
        home["render_params"]["manuscript"]["source"] = home["record_id"]
    elif damage == "link":
        home["cause_event_ids"] = []
    elif damage == "run":
        world["completed_adventures"][0]["objective"]["study_volume"] = "wrong volume"
    with pytest.raises(ValueError):
        Simulator.from_dict(state)
