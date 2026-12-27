"""A copy may be read by many. The original can change hands only once."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character_model.death_resolution import mark_character_dead
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.app.archive_visits import archive_visits, consult_copy
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.writers import writer_history
from fantasy_simulator.app.inscription_studies import study_inscription, study_options
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.ui.screen_watch import watch_lines
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.inscriptions import learned_words
from tests.support.study_day import FAILURES, verify_reading_retry
from tests.test_adventure_decisions import _ctx
from tests.test_adventure_routes import advance_due


@pytest.fixture(scope="module")
def lost():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "4"))
    return sim.to_dict()


def _family(sim):
    world = sim.world
    ivo = world.get_character_by_id("ivo")
    ivo.age = 60
    ivo.add_relation_tag("mira", "child")
    world.get_character_by_id("mira").add_relation_tag("ivo", "parent")
    mark_character_dead(ivo, world)
    sim._record_world_event("death", kind="death", primary_actor_id="ivo", location_id=ivo.location_id)
    sim.advance_days(1)


@pytest.fixture
def family(lost):
    sim = Simulator.from_dict(deepcopy(lost))
    _family(sim)
    return sim


def _offer(sim, *, local=False, take=True):
    if local:
        sim.world.get_character_by_id("mira").location_id = "loc_stormwatch_keep"
    return next(v for v in archive_visits(sim) if v.student_id == "mira" and "close" in v.words
                and bool(v.recovery_operation) == take)


def _item(sim):
    return next(i for i in sim.world.assets.artifacts.values()
                if i.kind == "lore_fragment" and i.owner == AssetRef("character", "ivo"))


def _take_first(sim):
    item = _item(sim)
    sim.world.assets.move_artifact(item.artifact_id, item.owner, AssetRef("character", "tess"),
                                   operation_id="another", tick=sim.elapsed_days + 1, reason="recovered")


def test_writing_and_death_and_parentage_are_separate_requirements(lost):
    sim = Simulator.from_dict(deepcopy(lost))
    assert not any(v.recovery_operation for v in archive_visits(sim))
    ivo = sim.world.get_character_by_id("ivo")
    mark_character_dead(ivo, sim.world)
    sim.advance_days(1)
    assert not any(v.recovery_operation for v in archive_visits(sim))
    sim._record_world_event("death", kind="death", primary_actor_id="ivo", location_id=ivo.location_id)
    sim.advance_days(1)
    assert not any(v.recovery_operation for v in archive_visits(sim))
    sim.world.get_character_by_id("mira").add_relation_tag("ivo", "parent")
    request = _offer(sim)
    assert request.recovery_operation == _item(sim).history[-1]
    assert not any(v.recovery_operation for v in archive_visits(sim) if v.student_id == "tess")
    _take_first(sim)
    before = sim.to_dict()
    with pytest.raises(ValueError, match="Unavailable"):
        consult_copy(sim, request, "close")
    assert sim.to_dict() == before


@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("take", [False, True])
def test_optional_recovery_retains_ownership_and_creates_a_second_reading(family, local, take):
    sim = family
    visit = _offer(sim, local=local, take=take)
    before = _item(sim)
    result = consult_copy(sim, visit, "close")
    if not local:
        assert result.objective.study_recovery == visit.recovery_operation
        sim = Simulator.from_dict(sim.to_dict())
        assert _item(sim) == before
        sim.advance_days(100)
    world = sim.world
    lesson, = world.get_events_by_kind("archive_consulted")
    student = world.get_character_by_id("mira")
    item = _item(sim)
    assert learned_words(world, item, student) == {"close"}
    assert item.owner == before.owner and item.inscription == before.inscription
    if take:
        assert lesson.render_params["recovered_original"] is True
        assert item.custodian == AssetRef("character", student.char_id)
        assert world.assets.operations[item.history[-1]]["event_id"] == lesson.record_id
        option = next(o for o in study_options(sim) if o.artifact_id == item.artifact_id)
        note = study_inscription(sim, option)
        assert note.cause_event_ids == [lesson.record_id, visit.note_id]
        assert note.render_params["original"] == world.get_event_by_id(visit.note_id).render_params["original"]
    else:
        assert item == before and "recovered_original" not in lesson.render_params
    compact_world_history(world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                          completed_adventure_recent_years=0, max_rumor_archive=0)
    resumed = Simulator.from_dict(sim.to_dict())
    assert resumed.to_dict() == sim.to_dict()


def test_prior_collector_keeps_original_and_visitor_keeps_the_word(family):
    sim = family
    visit = _offer(sim)
    consult_copy(sim, visit, "close")
    sim.advance_days(2)
    _take_first(sim)
    sim.advance_days(visit.travel.outbound)
    lesson, = sim.world.get_events_by_kind("archive_consulted")
    assert lesson.render_params["recovered_original"] is False
    assert "asset_operations" not in lesson.render_params
    assert tr("study.already_taken") in " ".join(watch_lines(sim))
    resumed = Simulator.from_dict(sim.to_dict())
    assert _item(resumed).custodian == AssetRef("character", "tess")
    assert learned_words(resumed.world, _item(resumed), resumed.world.get_character_by_id("mira")) == {"close"}


@pytest.mark.parametrize("local", [True, False])
def test_interrupted_recording_reverts_the_lesson_receipt_and_clock(family, monkeypatch, local):
    sim = family
    visit = _offer(sim, local=local)
    if not local:
        run = consult_copy(sim, visit, "close")
        sim.advance_days(visit.travel.outbound + 1)
    before = deepcopy(sim.to_dict())
    record = sim._record_world_event

    def fail(*args, **kwargs):
        event = record(*args, **kwargs)
        if event.kind == "archive_consulted":
            raise RuntimeError("interrupted lesson")
        return event

    monkeypatch.setattr(sim, "_record_world_event", fail)
    with pytest.raises(RuntimeError, match="interrupted"):
        if local:
            consult_copy(sim, visit, "close")
        else:
            advance_due(sim, run)
    assert sim.to_dict() == before


@pytest.mark.parametrize("field", ["receipt", "flag", "request", "unsolicited", "writer"])
def test_false_receipts_and_unrequested_recoveries_fail_load(family, field):
    visit = _offer(family)
    consult_copy(family, visit, "close")
    family.advance_days(100)
    data = family.to_dict()
    records = data["world"]["event_records"]
    params = next(e["render_params"] for e in records if e["kind"] == "archive_consulted")
    if field == "receipt":
        params["asset_operations"] = []
    elif field == "flag":
        params["recovered_original"] = 1
    elif field == "writer":
        next(e for e in records if e["kind"] == "death")["primary_actor_id"] = "tess"
    elif field == "request":
        params["recovery_operation"] = "missing"
    else:
        start = next(e for e in records if "archive" in e.get("render_params", {}))
        del start["render_params"]["archive"]["recovery_operation"]
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


@pytest.mark.parametrize("local", [True, False])
def test_reading_without_collecting_never_locks_a_child_out_of_the_archive(family, local):
    first = _offer(family, local=local, take=False)
    consult_copy(family, first, "close")
    if not local:
        family.advance_days(100)
    sim = Simulator.from_dict(family.to_dict())
    revisit, = [v for v in archive_visits(sim) if v.recovery_operation and v.student_id == "mira"]
    assert not revisit.words and revisit.note_id == first.note_id
    original = _item(sim)
    student = sim.world.get_character_by_id("mira")
    assert learned_words(sim.world, original, student) == {"close"}
    with pytest.raises(ValueError):
        consult_copy(sim, revisit, "close")
    result = consult_copy(sim, revisit, None)
    if not local:
        assert result.objective.study_recovery and not result.objective.study_root
        sim = Simulator.from_dict(sim.to_dict())
        assert _item(sim) == original
        sim.advance_days(100)
    student = sim.world.get_character_by_id("mira")
    lesson, pickup = sim.world.get_events_by_kind("archive_consulted")
    assert lesson.render_params["taught_root"] == "close"
    assert pickup.render_params["taught_root"] is None and pickup.render_params["recovered_original"] is True
    assert _item(sim).custodian == AssetRef("character", student.char_id)
    assert learned_words(sim.world, _item(sim), student) == {"close"}
    assert not any(v.recovery_operation for v in archive_visits(sim))
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


@pytest.mark.parametrize("channel", ["ja", "en", "api"])
def test_known_words_do_not_count_as_a_second_lesson_on_pickup(family, channel):
    sim = family
    consult_copy(sim, _offer(sim, local=True, take=False), "close")
    visit = next(v for v in archive_visits(sim) if v.recovery_operation and not v.words)
    service = FantasyAppService(sim)
    if channel == "api":
        reply = service.handle_command({"command": "consult_copy", "visit": visit.to_dict(), "word": None})
        assert reply.data["days_advanced"] == 1
    else:
        with use_locale(channel):
            args = str(len(study_options(sim)) + 1), str(archive_visits(sim).index(visit) + 1)
            before = sim.to_dict()
            assert not show_studies(sim, _ctx(*args, ""))
            assert sim.to_dict() == before
            ctx = _ctx(*args, "1")
            assert show_studies(sim, ctx)
            assert tr("study.recovered") in ctx.out.text and tr("study.no_lesson") in ctx.out.text
    reply = service.handle_command({"command": "get_inscription_studies"})
    assert len(reply.data["learned"]) == 1
    assert reply.data["revisits"][0]["recovered_original"] is True
    data = sim.to_dict()
    record = next(e for e in data["world"]["event_records"] if e["kind"] == "archive_consulted")
    record["render_params"]["taught_root"] = None
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


def test_recovery_is_only_valid_on_an_actual_study_trip(family):
    with pytest.raises(ValueError):
        AdventureObjective(purpose="explore", study_recovery="missing").validate()
    visit = _offer(family)
    with pytest.raises(ValueError):
        consult_copy(family, replace(visit, recovery_operation="invented"), "close")


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_visit_option_and_outcome_are_visible_in_both_locales_and_service(family, locale):
    with use_locale(locale):
        visit = _offer(family, local=True)
        row = str(archive_visits(family).index(visit) + 1)
        ctx = _ctx(str(len(study_options(family)) + 1), row, "1")
        assert show_studies(family, ctx)
        assert tr("study.seek_original") in ctx.out.text
        ctx = _ctx("")
        assert not show_studies(family, ctx)
        assert tr("study.recovered") in ctx.out.text
        response = FantasyAppService(family).handle_command({"command": "get_inscription_studies"})
        assert response.data["learned"][0]["recovered_original"] is True


@pytest.mark.parametrize("writer_lost", [True, False])
def test_battle_death_proves_loss_only_for_the_defeated_writer(lost, writer_lost):
    sim = Simulator.from_dict(deepcopy(lost))
    world = sim.world
    ivo = world.get_character_by_id("ivo")
    ivo.age = 60
    ivo.add_relation_tag("mira", "child")
    world.get_character_by_id("mira").add_relation_tag("ivo", "parent")
    winner, loser = ("tess", "ivo") if writer_lost else ("ivo", "tess")
    mark_character_dead(world.get_character_by_id(loser), world)
    battle = sim._record_world_event(
        "battle", kind="battle_fatal", primary_actor_id=winner,
        secondary_actor_ids=[loser], location_id=ivo.location_id,
    )
    sim.advance_days(1)
    assert battle in writer_history(sim, loser).events
    assert battle not in writer_history(sim, winner).events
    if not writer_lost:
        # Death with missing evidence must not turn an earlier victory into proof.
        mark_character_dead(ivo, world)
        assert not any(v.recovery_operation for v in archive_visits(sim))
        return
    consult_copy(sim, _offer(sim, local=True), "close")
    world.year += 30
    for location in world.grid.values():
        location.recent_event_ids.clear()
    compact_world_history(world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                          completed_adventure_recent_years=0, max_rumor_archive=0)
    loaded = Simulator.from_dict(sim.to_dict())
    assert battle.record_id in {e.record_id for e in writer_history(loaded, "ivo").events}
    assert _item(loaded).custodian == AssetRef("character", "mira")


@pytest.mark.parametrize("method", FAILURES)
def test_interrupted_reading_can_be_retried(family, method, monkeypatch):
    visit = _offer(family, local=True)
    verify_reading_retry(family, lambda g: consult_copy(g, visit, "close"), method, monkeypatch)
