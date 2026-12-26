"""Reach the writer’s copy, spend a day, and learn one attested word about this source."""

import json
from copy import deepcopy

import pytest

from fantasy_simulator.adventure.constants import CHOICE_RETREAT
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.character_model.death_resolution import mark_character_dead
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.app.archive_visits import archive_visits, consult_copy
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.inscription_studies import study_options
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.inscriptions import reading_for
from fantasy_simulator.world_language.studies import saved_reading
from tests.test_adventure_decisions import _ctx
from tests.test_adventure_routes import advance_due


@pytest.fixture(scope="module")
def repaired():
    sim = new_crossroads()
    assert not archive_visits(sim)
    play_opening(sim, _ctx("1", "4"))
    return sim.to_dict()


@pytest.fixture
def game(repaired):
    return Simulator.from_dict(deepcopy(repaired))


def _trip(sim):
    return next(v for v in archive_visits(sim) if v.student_id == "mira" and "old" in v.words)


def _reading(sim, visit):
    world = sim.world
    item = world.assets.artifacts[world.get_event_by_id(visit.note_id).render_params["artifact_id"]]
    return reading_for(world, item, world.get_character_by_id(visit.student_id))


def _compact(sim):
    compact_world_history(sim.world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                          completed_adventure_recent_years=0, max_rumor_archive=0)


def test_trip_reaches_the_copy_after_its_author_dies_and_survives_two_reloads(game, tmp_path):
    world = game.world
    visit = _trip(game)
    original = saved_reading(world.get_event_by_id(visit.note_id))
    prior = _reading(game, visit)
    student = world.get_character_by_id(visit.student_id)
    fluency = dict(student.known_languages)
    assert visit.travel and "old" not in prior.words
    mark_character_dead(world.get_character_by_id("tess"), world)
    assets = deepcopy(world.assets.to_dict())
    run = consult_copy(game, visit, "old")
    start = world.get_event_by_id(run.related_event_ids[0])
    assert visit.note_id in start.cause_event_ids and start.location_id == visit.origin
    assert run.schedule.initial_provisions == visit.travel.budget
    assert not any(v.student_id == student.char_id for v in archive_visits(game))
    game.advance_days(visit.travel.outbound)
    assert _reading(game, visit) == prior
    path = str(tmp_path / "journey.json")
    assert save_simulation(game, path)
    resumed = load_simulation(path, restore_locale=False)
    assert resumed.to_dict() == game.to_dict()
    for sim in game, resumed:
        sim.advance_days(1)
        assert sim.world.character_presence_location_id(sim.world.get_character_by_id("mira")) == visit.destination
        assert _reading(sim, visit) == prior
        sim.advance_days(visit.travel.handling)
        assert _reading(sim, visit).words == prior.words | {"old"}
        sim.advance_days(visit.travel.returning)
    assert resumed.to_dict() == game.to_dict()
    assert run.outcome == "safe_return" and run.objective.status == "completed"
    assert not run.loot_summary and world.assets.to_dict() == assets
    assert student.known_languages == fluency and student.location_id == visit.origin
    lesson, = world.get_events_by_kind("archive_consulted")
    assert lesson.location_id == visit.destination and visit.note_id in lesson.cause_event_ids
    assert not any(v.student_id == "mira" and v.note_id == visit.note_id for v in archive_visits(game))
    for locale in "ja", "en":
        for record in (lesson, world.get_events_by_kind("adventure_study_returned")[0]):
            assert student.name in render_event_record(record, locale, world, strict=True)
    _compact(game)
    assert save_simulation(game, path)
    restored = load_simulation(path, restore_locale=False)
    assert restored.to_dict() == game.to_dict()
    assert saved_reading(restored.world.get_event_by_id(visit.note_id)) == original
    assert _reading(restored, visit).words == prior.words | {"old"}
    assert restored.world.get_event_by_id(lesson.record_id).primary_actor_id == "mira"
    game.advance_days(360)
    restored.advance_days(360)
    assert game.to_dict() == restored.to_dict()


def test_retreat_teaches_nothing_and_the_same_note_can_be_tried_again(game):
    visit = _trip(game)
    prior = _reading(game, visit)
    run = consult_copy(game, visit, "old")
    game.advance_days(visit.travel.outbound)
    game.rng.seed(1)
    advance_due(game, run)
    assert run.pending_choice and not archive_visits(game)
    game = Simulator.from_dict(game.to_dict())
    assert game.resolve_adventure_choice(run.adventure_id, CHOICE_RETREAT)
    game.advance_days(80)
    trip = game.world.get_adventure_by_id(run.adventure_id)
    assert trip.outcome == "retreat" and trip.objective.status == "failed"
    assert not game.world.get_events_by_kind("archive_consulted")
    assert _reading(game, visit) == prior and _trip(game) == visit


def test_lost_route_prevents_dispatch_and_invalidates_old_estimate(game):
    visit = _trip(game)
    game.world.apply_route_blocked_change("route_002", True, recording=game._world_change_recording())
    before = deepcopy(game.to_dict())
    with pytest.raises(ValueError):
        consult_copy(game, visit, "old")
    assert not any(v.destination == visit.destination for v in archive_visits(game))
    assert before == game.to_dict()


def test_closed_road_during_travel_does_not_grant_the_word(game):
    visit = _trip(game)
    prior = _reading(game, visit)
    run = consult_copy(game, visit, "old")
    game.advance_days(2)
    game.world.apply_route_blocked_change("route_002", True, recording=game._world_change_recording())
    game.advance_days(40)
    assert run.objective.status == "failed" and _reading(game, visit) == prior
    assert not game.world.get_events_by_kind("archive_consulted")


def test_rollback_after_emitting_the_lesson_does_not_leak_knowledge(game, monkeypatch):
    visit = _trip(game)
    run = consult_copy(game, visit, "old")
    game.advance_days(visit.travel.outbound + 1)
    assert run.state == "exploring"
    before = deepcopy(game.to_dict())
    record = game._record_world_event

    def fail_after_writing(*args, **kwargs):
        event = record(*args, **kwargs)
        if event.kind == "archive_consulted":
            raise RuntimeError("lesson interrupted")
        return event

    monkeypatch.setattr(game, "_record_world_event", fail_after_writing)
    with pytest.raises(RuntimeError, match="lesson interrupted"):
        advance_due(game, run)
    assert "old" not in _reading(game, visit).words
    assert game.to_dict() == before
    monkeypatch.setattr(game, "_record_world_event", record)
    advance_due(game, run)
    assert "old" in _reading(game, visit).words


@pytest.mark.parametrize("local", [False, True])
def test_public_service_requires_a_current_offer_and_one_attested_word(game, local):
    visit = _trip(game)
    if local:
        game.world.get_character_by_id("mira").location_id = visit.destination
        game.adventure_steps_per_year = 0
    api = FantasyAppService(game)
    query = {"command": "get_inscription_studies"}
    before = deepcopy(game.to_dict())
    result = api.handle_command(query).data
    choice = next(v for v in result["visits"] if v["student_id"] == "mira" and v["note_id"] == visit.note_id)
    assert (choice["travel"] is None) == local
    action = {"command": "consult_copy", "visit": json.loads(json.dumps(choice, sort_keys=True)), "word": "old"}
    if not local:
        travel = dict(choice["travel"], outbound=float(choice["travel"]["outbound"]))
        with pytest.raises(ValueError, match="archive visit"):
            api.handle_command(dict(action, visit=dict(choice, travel=travel)))
    for invalid in (dict(action, word="road"), dict(action, visit=dict(choice, destination="nowhere")),
                    dict(action, force=True)):
        with pytest.raises(ValueError):
            api.handle_command(invalid)
    assert game.to_dict() == before
    response = api.handle_command(action).data
    assert response["days_advanced"] == int(local)
    if local:
        assert not game.world.active_adventures
    else:
        assert response["adventure_id"] == game.world.get_character_by_id("mira").active_adventure_id
        assert not api.handle_command(query).data["learned"]
        game.advance_days(100)
    lesson, = api.handle_command(query).data["learned"]
    assert lesson["note_id"] == visit.note_id and lesson["taught_root"] == "old"
    assert lesson["student_id"] == "mira"
    if local:
        assert lesson["record_id"] == response["record_id"]
    with pytest.raises(ValueError):
        api.handle_command(action)
    assert Simulator.from_dict(game.to_dict()).to_dict() == game.to_dict()


@pytest.mark.parametrize("locale, meaning", [("ja", "古い"), ("en", "old")])
def test_browsing_and_cancelling_are_free_then_the_two_readings_can_be_compared(game, locale, meaning):
    visit = _trip(game)
    with use_locale(locale):
        before = deepcopy(game.to_dict())
        action = str(len(study_options(game)) + 1)
        row = str(archive_visits(game).index(visit) + 1)
        for answers in ((action, ""), (action, row, "")):
            ctx = _ctx(*answers)
            assert not show_studies(game, ctx)
            assert meaning in ctx.out.text
            assert game.to_dict() == before
        ctx = _ctx(action, row, "1")
        assert show_studies(game, ctx)
        assert tr("study.risk") in ctx.out.text
        game.advance_days(100)
        ctx = _ctx("")
        assert not show_studies(game, ctx)
        assert "Mira" in ctx.out.text and "Tess" in ctx.out.text
        assert _reading(game, visit).partial_gloss(locale) in ctx.out.text


@pytest.mark.parametrize("field", ["note_id", "reader", "taught_root", "artifact_id", "adventure_id",
                                   "primary_actor_id", "location_id", "cause_event_ids"])
def test_forged_archive_visits_do_not_load(game, field):
    consult_copy(game, _trip(game), "old")
    game.advance_days(100)
    data = game.to_dict()
    lesson = next(r for r in data["world"]["event_records"] if r["kind"] == "archive_consulted")
    if field == "cause_event_ids":
        lesson[field] = []
    elif field in ("location_id", "primary_actor_id"):
        lesson[field] = "loc_ashenvale" if field == "location_id" else "ivo"
    else:
        lesson["render_params"][field] = "invented"
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


@pytest.mark.parametrize("field", ["study_root", "evidence_event_id", "status"])
def test_active_study_must_match_the_original_departure(game, field):
    run = consult_copy(game, _trip(game), "old")
    data = game.to_dict()
    entry = next(r for r in data["world"]["active_adventures"] if r["adventure_id"] == run.adventure_id)
    entry["objective"][field] = "completed" if field == "status" else "unknown"
    with pytest.raises(ValueError):
        Simulator.from_dict(data)
