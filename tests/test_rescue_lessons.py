"""What the rescued reader can leave on a rescuer's text, and who can read that word later."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.adventure.archive import archive_reference
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.archive_visits import archive_visits
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.inscription_studies import rescue_lessons, study_inscription
from fantasy_simulator.app.relief import rescue_calls, start_rescue
from fantasy_simulator.app.writers import writer_history
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.inscription_presenter import lesson_word
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.ui.screen_watch import show_watch, watch_lines
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.inscriptions import learned_words, reading_for
from tests.test_adventure_decisions import _ctx


@pytest.fixture(scope="module")
def returned():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "4"))
    plan = next(p for c in rescue_calls(sim) if c.target_id == "ivo" for p in c.plans if p.leader_id == "tess")
    start_rescue(sim, plan)
    for day in (76, 118):
        assert sim.elapsed_days == day
        assert not rescue_lessons(sim)
        assert show_watch(sim, _ctx("1"))
    assert sim.elapsed_days == 153
    assert [o.taught_root for o in rescue_lessons(sim)] == ["close", "guard"]
    return sim.to_dict()


@pytest.fixture
def game(returned):
    return Simulator.from_dict(deepcopy(returned))


@pytest.mark.parametrize("locale,index,word", [("ja", "4", "close"), ("en", "5", "guard")])
def test_the_holder_chooses_one_word_in_person_and_keeps_the_original(game, locale, index, word):
    with use_locale(locale):
        sim = game
        world = sim.world
        option = next(o for o in rescue_lessons(sim) if o.taught_root == word)
        pupil, reader = (world.get_character_by_id(key) for key in ("tess", "ivo"))
        assert (option.pupil_id, option.reader_id) == (pupil.char_id, reader.char_id)
        source = world.assets.artifacts[option.artifact_id]
        assert source.custodian.reference_id == pupil.char_id
        original = deepcopy(source)
        fluency = deepcopy(pupil.known_languages)
        before = reading_for(world, source, pupil)
        assert before.words == {"road", "old"}
        snapshot = deepcopy(sim.to_dict())
        line = tr("study.rescue_offer", name=reader.name, pupil=pupil.name, action="[25]")
        assert watch_lines(sim, studies=25).count(line) == 1
        cancel = _ctx("")
        assert not show_studies(sim, cancel)
        assert tr("study.rescue_cost") in cancel.out.text
        assert sim.to_dict() == snapshot

        ctx = _ctx(index)
        assert show_studies(sim, ctx)
        assert sim.elapsed_days == 154
        assert world.assets.artifacts[option.artifact_id] == original
        assert pupil.known_languages == fluency
        after = reading_for(world, source, pupil)
        assert after.words == before.words | {word}
        assert after.partial_gloss(locale) in ctx.out.text
        assert tr("study.memory", word=lesson_word(option.reading, word), name=pupil.name) in ctx.out.text
        assert {o.taught_root for o in rescue_lessons(sim)} == {"close", "guard"} - {word}
        note = world.get_events_by_kind("inscription_studied")[-1]
        assert note.cause_event_ids[-1] == option.rescue_event_id
        for key in ("tess", "ivo"):
            assert note in writer_history(sim, key).events

        other = Simulator.from_dict(snapshot)
        api = FantasyAppService(other)
        query = {"command": "get_inscription_studies"}
        assert option.to_dict() in api.handle_command(query).data["options"]
        response = api.handle_command({"command": "study_inscription", "option": option.to_dict()})
        assert response.data["record_id"] == note.record_id
        assert api.handle_command(query).data["notes"][-1]["rescue_event_id"] == option.rescue_event_id
        assert other.to_dict() == sim.to_dict()
        with pytest.raises(ValueError, match="stale"):
            api.handle_command({"command": "study_inscription", "option": option.to_dict()})
        assert other.to_dict() == sim.to_dict()


def test_only_the_chosen_word_can_travel_and_the_rescue_survives_retention(game):
    option, other = rescue_lessons(game)
    note = study_inscription(game, option)
    world = game.world
    world.get_character_by_id("mira").known_languages = {}
    compact_world_history(world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                          completed_adventure_recent_years=0, max_rumor_archive=0)
    restored = Simulator.from_dict(deepcopy(game.to_dict()))
    assert restored.world.get_event_by_id(option.rescue_event_id)
    assert restored.world.get_event_by_id(note.record_id)
    item = restored.world.assets.artifacts[option.artifact_id]
    assert option.taught_root in learned_words(restored.world, item, restored.world.get_character_by_id("tess"))
    assert other.taught_root in note.render_params["words"]
    with pytest.raises(ValueError, match="attested"):
        archive_reference(note, other.taught_root, "mira")
    visit, = [v for v in archive_visits(restored) if v.note_id == note.record_id and v.student_id == "mira"]
    assert visit.words == (option.taught_root,)
    assert not any(v for v in archive_visits(restored) if v.note_id == note.record_id and v.student_id == "tess")
    for sim in (game, restored):
        sim.advance_days(360)
    assert restored.to_dict() == game.to_dict()


@pytest.mark.parametrize("key", ["tess", "ivo"])
@pytest.mark.parametrize("field,value", [
    ("location_id", "loc_stormwatch_keep"), ("active_adventure_id", "away"),
    ("alive", False), ("injury_status", "serious"),
])
def test_stale_meeting_never_spends_the_day(game, key, field, value):
    option = rescue_lessons(game)[0]
    setattr(game.world.get_character_by_id(key), field, value)
    count = len(game.world.event_records)
    assert not rescue_lessons(game)
    with pytest.raises(ValueError, match="no longer available"):
        study_inscription(game, option)
    assert len(game.world.event_records) == count and game.elapsed_days == 153


def test_a_companion_or_the_wrong_receipt_cannot_stand_in_for_the_rescuer(game):
    option = rescue_lessons(game)[0]
    snapshot = deepcopy(game.to_dict())
    for wrong in (replace(option, pupil_id="mira"), replace(option, reader_id="mira"),
                  replace(option, custody_operation="crossroads:letter:ivo"), replace(option, rescue_event_id=None)):
        with pytest.raises(ValueError, match="no longer available"):
            study_inscription(game, wrong)
    assert game.to_dict() == snapshot
    event = game.world.get_event_by_id(option.rescue_event_id)
    event.render_params["participant_roles"]["ivo"] = "companion"
    assert not rescue_lessons(game)


@pytest.fixture(scope="module")
def taught(returned):
    sim = Simulator.from_dict(deepcopy(returned))
    for lesson in rescue_lessons(sim):
        study_inscription(sim, lesson)
    assert not rescue_lessons(sim)
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()
    return sim.to_dict()


@pytest.mark.parametrize("damage", [
    "evidence", "receipt", "target", "leader", "origin", "pupil", "keeper", "missing", "survey", "summary",
    "chronology", "repeated",
])
def test_a_rescue_lesson_is_tied_to_the_earlier_pair_and_new_word(taught, damage):
    data = deepcopy(taught)
    records = data["world"]["event_records"]
    rescue = next(e for e in records if e["kind"] == "adventure_rescued")
    first, last = [e for e in records if "rescue_event_id" in e["render_params"]]
    params = last["render_params"]
    if damage == "evidence":
        last["cause_event_ids"].pop()
    elif damage == "receipt":
        params["custody_operation"] = "crossroads:letter:ivo"
    elif damage == "target":
        rescue["render_params"]["target_id"] = "mira"
    elif damage == "leader":
        rescue["render_params"]["participant_roles"]["tess"] = "companion"
    elif damage == "origin":
        params["rescue_event_id"] = last["cause_event_ids"][-1] = first["record_id"]
    elif damage == "pupil":
        last["secondary_actor_ids"] = ["mira"]
    elif damage == "keeper":
        params["keeper_id"] = "ivo"
    elif damage == "missing":
        del params["taught_root"]
    elif damage == "survey":
        del params["survey"]
    elif damage == "summary":
        last["summary_key"] = "study.taught"
    elif damage == "chronology":
        rescue["absolute_day"] = first["absolute_day"]
    elif damage == "repeated":
        params["taught_root"] = first["render_params"]["taught_root"]
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


def test_reordered_skill_tables_keep_the_rescue_and_following_year_replayable(returned, game):
    payload = deepcopy(returned)
    for actor in payload["characters"]:
        actor["skills"] = dict(reversed(actor["skills"].items()))
    other = Simulator.from_dict(payload)
    for sim in (game, other):
        sim.advance_days(360)
    assert other.to_dict() == game.to_dict()
