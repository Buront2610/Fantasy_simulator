"""A second generation follows real records from the Crossroads opening."""

from dataclasses import replace

import pytest

from fantasy_simulator.app import campaign
from fantasy_simulator.app.archive_visits import archive_visits
from fantasy_simulator.app.inscription_studies import study_inscription, study_options
from fantasy_simulator.app.repair_outings import repair_outings
from fantasy_simulator.app.watch import advance_until_watch
from fantasy_simulator.app.writers import writer_history
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.i18n import get_locale, set_locale, tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.inscription_presenter import repair_loan_lines
from fantasy_simulator.ui.screen_crossroads import start_crossroads
from fantasy_simulator.ui.screen_roster import _relationship_memory_lines
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.ui.screen_watch import show_watch
from fantasy_simulator.world_history.repairs import repair_history
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_language.inscriptions import learned_words
from tests.test_adventure_decisions import _ctx


@pytest.mark.parametrize(("lang", "claim"), [("ja", True), ("en", False)])
def test_replay_to_a_real_child_then_decide_what_to_bring_back(tmp_path, lang, claim, monkeypatch):
    """An older campaign predating friendly sparring retains its four distant heirs."""
    old = [replace(rule, friendly_sparring=False) for rule in campaign.campaign_customs()]
    monkeypatch.setattr(campaign, "campaign_customs", lambda: old)
    monkeypatch.setattr(campaign, "campaign_innovations", list)
    previous = get_locale()
    try:
        ctx = _ctx()
        sim = start_crossroads(["--legacy", "--lang", lang], ctx)
        assert get_locale() == lang
        world = sim.world
        assert world.year == 1065
        assert tr("crossroads.legacy.title", year=1065) in ctx.out.text
        assert not sim.get_pending_adventure_choices()
        visits = archive_visits(sim)
        recoveries = [v for v in visits if v.recovery_operation]
        assert len({v.student_id for v in recoveries}) == 4
        assert [v.travel.outbound for v in recoveries] == [28, 34, 42, 54]
        for v in recoveries:
            assert v.words == ("close",)
            assert any(s.note_id == v.note_id and s.student_id == v.student_id
                       and not s.recovery_operation for s in visits)
        child = recoveries[0 if claim else -1]
        visit = next(v for v in visits if v.student_id == child.student_id and v.note_id == child.note_id
                     and bool(v.recovery_operation) == claim)
        note = world.get_event_by_id(visit.note_id)
        assert (note.primary_actor_id, note.year) == ("ivo", 1000)
        for year, kind, actor in (
            (1000, "adventure_road_repaired", "mira"), (1000, "adventure_rescued", "tess"),
            (1009, "adventure_rescued", "ivo"), (1015, "marriage", "ivo"),
            (1018, "birth", recoveries[1].student_id), (1020, "birth", recoveries[3].student_id),
            (1021, "birth", recoveries[0].student_id), (1022, "birth", recoveries[2].student_id),
            (1046, "death", "ivo"),
        ):
            record, = [e for e in world.get_events_by_kind(kind) if e.primary_actor_id == actor and e.year == year]
            assert render_event_record(record, world=world) in ctx.out.text
        key = note.render_params["artifact_id"]
        original = world.assets.artifacts[key].inscription
        assert len(study_options(sim)) == 1
        assert show_studies(sim, _ctx("2", str(visits.index(visit) + 1), "1"))
        path = str(tmp_path / "legacy.json")
        assert save_simulation(sim, path)
        resumed = load_simulation(path, restore_locale=False)
        assert resumed.to_dict() == sim.to_dict()
        if not claim:
            assert advance_until_watch(resumed, 365)["days_advanced"] == 55
            pending, = resumed.get_pending_adventure_choices()
            assert pending["character_id"] == visit.student_id
            assert resumed.resolve_adventure_choice(pending["adventure_id"])
        assert advance_until_watch(resumed, 365)["days_advanced"] == (30 if claim else 2)
        assert advance_until_watch(resumed, 365)["days_advanced"] == (28 if claim else 54)
        world = resumed.world
        item = world.assets.artifacts[key]
        assert item.inscription == original
        assert item.owner == AssetRef("character", "ivo")
        student = world.get_character_by_id(visit.student_id)
        assert "close" in learned_words(world, item, student)
        if claim:
            assert item.custodian == AssetRef("character", student.char_id)
            choice, = [opt for opt in study_options(resumed) if opt.artifact_id == key]
            second = study_inscription(resumed, choice)
            assert visit.note_id in second.cause_event_ids
        else:
            assert item.custodian == AssetRef("site", visit.destination)
            assert any(v.student_id == visit.student_id and v.recovery_operation and not v.words
                       for v in archive_visits(resumed))
    finally:
        set_locale(previous)


def test_a_child_already_at_the_archive_can_recover_the_original_in_one_day():
    with use_locale("ja"):
        ctx = _ctx()
        sim = start_crossroads(["--legacy", "--lang", "ja"], ctx)
        world = sim.world
        assert world.year == 1065
        visits = archive_visits(sim)
        returns = [v for v in visits if v.recovery_operation]
        assert len({v.student_id for v in returns}) == 5
        assert [v.travel.outbound if v.travel else 0 for v in returns] == [0, 24, 24, 28, 28]
        local = returns[0]
        events = writer_history(sim, "ivo").events
        assert [e.year for e in events if e.kind == "birth"] == [1018, 1020, 1021, 1025, 1027]
        assert any(e.year == 1048 and e.kind == "adventure_rescued" and e.primary_actor_id == returns[2].student_id
                   for e in events)
        assert any(e.year == 1049 and e.kind == "adventure_rescued" and e.primary_actor_id == returns[1].student_id
                   for e in events)
        memories = _relationship_memory_lines(world, world.get_character_by_id("ivo"))
        assert "1000年4月28日" in memories[0] and "1035年3月29日" in memories[0]
        assert "テスがイヴォ" in memories[0] and "イヴォがテス" in memories[0]
        assert memories[0] in ctx.out.text
        assert events[-1].kind == "death" and events[-1].year == 1050
        assert render_event_record(events[-1], world=world) in ctx.out.text
        note = world.get_event_by_id(local.note_id)
        assert note.primary_actor_id == "ivo"
        key = note.render_params["artifact_id"]
        before = world.assets.artifacts[key]
        day = sim.elapsed_days
        assert show_studies(sim, _ctx("2", str(visits.index(local) + 1), "1"))
        assert sim.elapsed_days == day + 1
        after = world.assets.artifacts[key]
        assert after.inscription == before.inscription
        assert after.owner == before.owner == AssetRef("character", "ivo")
        assert after.custodian == AssetRef("character", local.student_id)
        assert "close" in learned_words(world, after, world.get_character_by_id(local.student_id))

        study = _ctx("2")
        assert show_studies(sim, study)
        assert tr("study.repair_ready") in study.out.text
        survey = world.get_events_by_kind("inscription_studied")[-1]
        assert survey.primary_actor_id == local.student_id
        arrival = world.get_event_by_id(survey.render_params["arrival_id"])
        assert arrival.kind == "journey" and arrival.year == 1064
        assert arrival.render_params["from_location_id"] == "loc_eastwatch_tower"
        assert arrival.location_id == local.destination and arrival.record_id in survey.cause_event_ids
        assert world.location_name("loc_eastwatch_tower") in study.out.text
        closure = world.get_event_by_id(survey.render_params["survey"]["closure_event_id"])
        assert closure.year == 1056 and closure.render_params["route_id"] == "route_007"
        assert show_studies(sim, _ctx("4", "1", "1"))
        assert sim.elapsed_days == day + 2
        assert advance_until_watch(sim, 90)["days_advanced"] == 13
        decision, = sim.get_pending_adventure_choices()
        assert sim.resolve_adventure_choice(decision["adventure_id"])
        assert advance_until_watch(sim, 90)["days_advanced"] == 2
        row = repair_history(world)[-1]
        assert row.survey == survey and not row.first_crossing
        assert row.work.primary_actor_id == returns[2].student_id
        assert advance_until_watch(sim, 90)["days_advanced"] == 12
        outing = repair_outings(sim)[0]
        assert outing.plan.leader_id == local.student_id and outing.plan.destination == "loc_ironvein_mine"
        assert show_watch(sim, _ctx("8", "1", "1"))
        assert advance_until_watch(sim, 90)["days_advanced"] == 13
        row = repair_history(world)[-1]
        assert row.first_crossing.primary_actor_id == local.student_id
        assert row.first_crossing.render_params["days_saved"] == 12
        assert row.loans[0].cause_event_id == row.reopening.record_id
        history = _ctx()
        assert not show_studies(sim, history)
        for event in (survey, row.work, row.first_crossing):
            assert render_event_record(event, world=world) in history.out.text

        compact_world_history(world, max_completed_adventures=0, completed_adventure_recent_years=-1,
                              max_event_records=1, recent_years=-1)
        sim = Simulator.from_dict(sim.to_dict())
        first, last = repair_history(sim.world)
        assert last.first_crossing.record_id == row.first_crossing.record_id

        # Preserve the builder's recorded name even when the display language changes.
        builder = first.work.render_params["name"]
        for lang in ("ja", "en"):
            with use_locale(lang):
                reread = _ctx("")
                assert not show_studies(sim, reread)
                report = reread.out.text
                assert "rhagu → thikith" in report and "fehes" in report
                assert "rsago" in report and "rhsago" in report and "Sindral" in report
                assert any(builder in line and "1000" in line and "rsago" in line for line in report.splitlines())

        # A legacy event can have its original summary but no display name.
        del first.work.render_params["name"]
        loans = repair_loan_lines(sim.world, last.work.render_params["adventure_id"])
        assert any(tr("rumor_someone") in line and "rhsago" in line for line in loans)
