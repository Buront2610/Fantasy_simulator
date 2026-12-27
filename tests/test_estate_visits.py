"""When a finder dies before writing, a reader has to go to the original."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.app.estate_visits import copy_estate, estate_visits
from fantasy_simulator.app.exploration import exploration_leaders, exploration_options, start_exploration
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character_model.death_resolution import mark_character_dead
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.world_history.retention import compact_world_history
from tests.support.study_day import FAILURES, verify_reading_retry
from tests.test_adventure_decisions import _ctx


@pytest.fixture(scope="module")
def found():
    sim = Simulator(_build_default_world(12, 1), seed=1001, world_changes_per_year=1)
    plan = exploration_options(sim, exploration_leaders(sim)[0].char_id)[0]
    run = start_exploration(sim, plan, "lore_fragment")
    sim.advance_until_decision(80)
    sim.resolve_adventure_choice(run.adventure_id, "proceed_cautiously")
    sim.advance_days(60)
    assert run.is_resolved and run.objective.status == "completed"
    return sim.to_dict()


def _estate(found, *, local=True, duel=False):
    sim = Simulator.from_dict(deepcopy(found))
    world = sim.world
    item = world.assets.artifacts["artifact:loc_the_grey_pass:lore"]
    keeper = world.get_character_by_id(item.custodian.reference_id)
    reader = next(r for r in exploration_leaders(sim) if r.location_id != keeper.location_id)
    reader.known_languages[item.inscription_language] = 95
    if local:
        reader.location_id = keeper.location_id
    mark_character_dead(keeper, world)
    death = sim._record_world_event(
        "loss", kind="battle_fatal" if duel else "death", location_id=keeper.location_id,
        primary_actor_id=reader.char_id if duel else keeper.char_id,
        secondary_actor_ids=[keeper.char_id] if duel else [],
    )
    sim.advance_days(1)
    return sim, item, reader, death


def _options(sim):
    return FantasyAppService(sim).handle_command({"command": "get_inscription_studies"}).data


def _copy(sim, option):
    return FantasyAppService(sim).handle_command({"command": "copy_estate", "visit": option}).data


@pytest.mark.parametrize("duel", [False, True])
def test_reader_can_preserve_a_text_the_finder_never_copied(found, duel):
    sim, item, reader, death = _estate(found, duel=duel)
    before = deepcopy(sim.to_dict())
    page = _options(sim)
    assert not page["notes"] and not page["visits"] and not page["options"]
    assert page.get("estates")
    plan = next(v for v in page["estates"] if v["reader_id"] == reader.char_id)
    assert plan["travel"] is None and plan["estate_event_id"] == death.record_id
    assert plan["keeper_id"] == item.custodian.reference_id and "surface" not in plan
    with pytest.raises(ValueError, match="estate visit"):
        _copy(sim, dict(plan, words_recognized=float(plan["words_recognized"])))
    assert sim.to_dict() == before
    result = _copy(sim, plan)
    assert result["days_advanced"] == 1
    note = sim.world.get_event_by_id(result["record_id"])
    receipt = sim.world.assets.operations[item.history[-1]]
    assert note.location_id == death.location_id and note.primary_actor_id == reader.char_id
    assert note.cause_event_ids == [receipt["event_id"], death.record_id]
    assert note.render_params["original"]["surface"] == item.inscription
    assert note.render_params["proficiency"] == 95
    assert sim.world.assets.to_dict() == before["world"]["assets"]
    assert plan not in _options(sim)["estates"]
    with pytest.raises(ValueError):
        _copy(sim, plan)
    compact_world_history(sim.world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                          completed_adventure_recent_years=0, max_rumor_archive=0)
    state = sim.to_dict()
    assert Simulator.from_dict(state).to_dict() == state


def test_distant_reading_waits_for_actual_arrival_and_survives_return(found):
    sim, item, reader, death = _estate(found, local=False)
    plan = next(v for v in _options(sim)["estates"] if v["reader_id"] == reader.char_id)
    assert plan["travel"]
    result = _copy(sim, plan)
    run = sim.world.get_adventure_by_id(result["adventure_id"])
    assert run.objective.study_estate == item.history[-1] and not result["days_advanced"]
    assert not _options(sim)["estates"] and not _options(sim)["notes"]
    check = Simulator.from_dict(sim.to_dict())
    for s in (sim, check):
        s.advance_days(plan["travel"]["outbound"])
        assert not _options(s)["notes"]
        s.advance_days(100)
    assert check.to_dict() == sim.to_dict()
    assert run.objective.status == "completed" and run.is_resolved
    report, = _options(sim)["notes"]
    assert report["site_id"] == death.location_id and report["reader_id"] == reader.char_id
    assert report["causes"][-2:] == [death.record_id, run.related_event_ids[0]]
    assert report["surface"] == item.inscription
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_reader_can_back_out_of_either_prompt_and_examine_without_taking(found, locale):
    with use_locale(locale):
        sim, item, reader, _ = _estate(found)
        plans = estate_visits(sim)
        choice = next(i for i, v in enumerate(plans, 1) if v.reader_id == reader.char_id)
        before = deepcopy(sim.to_dict())
        for keys in (("1", ""), ("1", "1", "")):
            ctx = _ctx(*keys)
            assert not show_studies(sim, ctx)
            assert tr("estate.menu") in ctx.out.text and "estate." not in ctx.out.text
            assert sim.to_dict() == before
        ctx = _ctx("1", "1", str(choice))
        assert show_studies(sim, ctx)
        assert reader.name in ctx.out.text and "estate." not in ctx.out.text
        assert sim.world.assets.to_dict() == before["world"]["assets"]


def test_stale_estate_order_and_mixed_purpose_are_rejected(found):
    sim, item, reader, death = _estate(found)
    plan = next(v for v in estate_visits(sim) if v.reader_id == reader.char_id)
    with pytest.raises(ValueError):
        copy_estate(sim, replace(plan, estate_event_id="other"))
    with pytest.raises(ValueError):
        AdventureObjective(purpose="study", study_root="close", study_estate=item.history[-1],
                           evidence_event_id=death.record_id).validate()
    reader.known_languages.clear()
    with pytest.raises(ValueError):
        copy_estate(sim, plan)
    assert not _options(sim)["notes"]


@pytest.mark.parametrize("field", ["keeper_id", "estate_event_id", "location_id", "custody_operation"])
def test_an_unrelated_event_place_person_or_receipt_cannot_authorize_a_reading(found, field):
    sim, item, reader, death = _estate(found)
    copy_estate(sim, next(v for v in estate_visits(sim) if v.reader_id == reader.char_id))
    data = deepcopy(sim.to_dict())
    note = next(n for n in data["world"]["event_records"] if n["kind"] == "inscription_studied")
    if field == "location_id":
        note[field] = item.origin_site_id
        assert note[field] != death.location_id
    else:
        note["render_params"][field] = {"keeper_id": reader.char_id, "custody_operation": item.history[0],
                                        "estate_event_id": note["cause_event_ids"][0]}[field]
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


def test_a_reader_does_not_keep_the_preview_when_the_original_moves_in_transit(found):
    sim, item, reader, _ = _estate(found, local=False)
    plan = next(v for v in estate_visits(sim) if v.reader_id == reader.char_id)
    run = copy_estate(sim, plan)
    sim.advance_days(1)
    recipient = next(r for r in exploration_leaders(sim) if r.char_id != reader.char_id)
    holder = AssetRef("character", recipient.char_id)
    sim.world.assets.move_artifact(item.artifact_id, item.owner, holder, operation_id="moved_before_arrival",
                                   tick=sim.elapsed_days, reason="transferred")
    resumed = Simulator.from_dict(sim.to_dict())
    for branch in (sim, resumed):
        branch.advance_days(100)
        assert not _options(branch)["notes"]
        current = branch.world.assets.artifacts[item.artifact_id]
        assert current.owner == item.owner and current.custodian == holder
    assert run.is_resolved and run.objective.status == "invalidated" and run.objective.reason == "unavailable"
    assert sim.to_dict() == resumed.to_dict()


def test_a_shared_original_does_not_mix_proficiency_or_leak_into_a_fresh_query(found):
    sim, item, reader, _ = _estate(found)
    another = next(r for r in exploration_leaders(sim) if r.char_id != reader.char_id)
    another.location_id = reader.location_id
    another.known_languages = {item.inscription_language: 52}
    scores = {v.reader_id: v.proficiency for v in estate_visits(sim) if v.artifact_id == item.artifact_id}
    assert scores[reader.char_id] == 95 and scores[another.char_id] == 52
    another.known_languages.clear()
    assert another.char_id not in {v.reader_id for v in estate_visits(sim) if v.artifact_id == item.artifact_id}


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_equally_many_words_can_hide_a_difference_in_translation_before_departure(found, locale):
    with use_locale(locale):
        sim, item, translator, _ = _estate(found, local=False)
        nearby = next(r for r in exploration_leaders(sim) if r.char_id != translator.char_id)
        nearby.location_id = sim.world.get_character_by_id(item.custodian.reference_id).location_id
        nearby.known_languages = {item.inscription_language: 74}
        translator.known_languages = {item.inscription_language: 75}
        plans = {v.reader_id: v for v in estate_visits(sim) if v.artifact_id == item.artifact_id}
        local, distant = plans[nearby.char_id], plans[translator.char_id]
        assert not local.travel and distant.travel
        assert local.words_recognized == distant.words_recognized > 0
        before = sim.to_dict()
        ctx = _ctx("1", "1", "")
        assert not show_studies(sim, ctx)
        for person, plan, key in ((nearby, local, "estate.words_only"), (translator, distant, "estate.full_text")):
            estimate = tr("estate.plan", name=person.name, score=plan.proficiency,
                          count=plan.words_recognized, level=tr(key))
            assert estimate in ctx.out.text and key not in ctx.out.text
            assert person.name in estimate and str(plan.proficiency) in estimate and tr(key) in estimate
        assert item.inscription not in ctx.out.text
        assert sim.to_dict() == before


def test_a_second_reader_can_visit_the_same_estate_but_the_first_cannot_write_twice(found):
    sim, _, first, _ = _estate(found)
    second = next(r for r in exploration_leaders(sim) if r.char_id != first.char_id)
    second.location_id = first.location_id
    second.known_languages = first.known_languages.copy()
    for reader in (first, second):
        copy_estate(sim, next(v for v in estate_visits(sim) if v.reader_id == reader.char_id))
    state = sim.to_dict()
    assert Simulator.from_dict(state).to_dict() == state
    original, later = [e for e in state["world"]["event_records"] if e["kind"] == "inscription_studied"]
    later["primary_actor_id"] = original["primary_actor_id"]
    later["render_params"]["reader"] = first.name
    with pytest.raises(ValueError, match="Repeated estate"):
        Simulator.from_dict(state)
    records = sim.world.event_records
    index = next(i for i, event in enumerate(records) if event.record_id == later["record_id"])
    records[index] = replace(records[index], primary_actor_id=first.char_id, render_params=later["render_params"])
    with pytest.raises(ValueError, match="Repeated estate"):
        sim.to_dict()


@pytest.mark.parametrize("duel", [False, True])
def test_the_dead_can_leave_a_source_but_cannot_be_its_next_reader(found, duel):
    sim, _, reader, _ = _estate(found)
    deceased = next(r for r in exploration_leaders(sim) if r.char_id != reader.char_id)
    deceased.location_id = reader.location_id
    mark_character_dead(deceased, sim.world)
    sim._record_world_event(
        "loss", kind="battle_fatal" if duel else "death", location_id=reader.location_id,
        primary_actor_id=reader.char_id if duel else deceased.char_id,
        secondary_actor_ids=[deceased.char_id] if duel else [],
    )
    sim.advance_days(1)
    copy_estate(sim, next(v for v in estate_visits(sim) if v.reader_id == reader.char_id))
    state = sim.to_dict()
    assert Simulator.from_dict(state).to_dict() == state
    note = next(e for e in state["world"]["event_records"] if e["kind"] == "inscription_studied")
    note["primary_actor_id"] = deceased.char_id
    note["render_params"]["reader"] = deceased.name
    with pytest.raises(ValueError, match="after death"):
        Simulator.from_dict(state)


@pytest.mark.parametrize("method", FAILURES)
def test_interrupted_reading_can_be_retried(found, method, monkeypatch):
    sim, _, reader, _ = _estate(found)
    plan = next(v for v in estate_visits(sim) if v.reader_id == reader.char_id)
    verify_reading_retry(sim, lambda g: copy_estate(g, plan), method, monkeypatch)


def test_reading_can_be_retried_across_a_year_end(found, monkeypatch):
    sim, _, reader, _ = _estate(found)
    year = sim.world.year
    sim.advance_days(sim.world.days_per_year - sim.elapsed_days - 1)
    plan = next(v for v in estate_visits(sim) if v.reader_id == reader.char_id)
    verify_reading_retry(sim, lambda g: copy_estate(g, plan), "advance_until_decision", monkeypatch)
    assert (sim.world.year, sim.current_month, sim.current_day) == (year + 1, 1, 1)
