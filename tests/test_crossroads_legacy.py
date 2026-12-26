"""A second generation follows real records from the Crossroads opening."""

import pytest

from fantasy_simulator.app.archive_visits import archive_visits
from fantasy_simulator.app.inscription_studies import study_inscription, study_options
from fantasy_simulator.app.watch import advance_until_watch
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.i18n import get_locale, set_locale, tr
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.ui.screen_crossroads import start_crossroads
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_language.inscriptions import learned_words
from tests.test_adventure_decisions import _ctx


@pytest.mark.parametrize(("lang", "claim"), [("ja", True), ("en", False)])
def test_replay_to_a_real_child_then_decide_what_to_bring_back(tmp_path, lang, claim):
    previous = get_locale()
    try:
        ctx = _ctx()
        sim = start_crossroads(["--legacy", "--lang", lang], ctx)
        assert get_locale() == lang
        world = sim.world
        assert world.year == 1065
        assert tr("crossroads.legacy.title", year=1065) in ctx.out.text
        assert not sim.get_pending_adventure_choices()
        visit, = [v for v in archive_visits(sim) if v.recovery_operation]
        assert visit.words == ("close",)
        note = world.get_event_by_id(visit.note_id)
        assert (note.primary_actor_id, note.year) == ("ivo", 1000)
        for year, kind, actor in (
            (1000, "adventure_road_repaired", "mira"), (1000, "adventure_rescued", "tess"),
            (1009, "adventure_rescued", "ivo"), (1015, "marriage", "ivo"),
            (1018, "birth", visit.student_id), (1053, "death", "ivo"),
        ):
            record, = [e for e in world.get_events_by_kind(kind) if e.primary_actor_id == actor and e.year == year]
            assert render_event_record(record, world=world) in ctx.out.text
        key = note.render_params["artifact_id"]
        original = world.assets.artifacts[key].inscription
        assert show_studies(sim, _ctx("1", "2" if claim else "1", "1"))
        path = str(tmp_path / "legacy.json")
        assert save_simulation(sim, path)
        resumed = load_simulation(path, restore_locale=False)
        assert resumed.to_dict() == sim.to_dict()
        assert advance_until_watch(resumed, 365)["days_advanced"] == 20
        assert advance_until_watch(resumed, 365)["days_advanced"] == 18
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
            assert any(v.recovery_operation and not v.words for v in archive_visits(resumed))
    finally:
        set_locale(previous)
