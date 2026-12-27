"""A fixed source, a day's work, two readings, and a word that outlives its teacher."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.adventure.roadwork import available_repairs
from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character_model.death_resolution import mark_character_dead
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.app.crossroads import new_crossroads, opening_repairs, opening_surveys
from fantasy_simulator.app.inscription_studies import study_inscription, study_options
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_results import _update_dirty_state_for_action
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.world import World
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.language.state import LanguageEvolutionRecord
from fantasy_simulator.world_language.inscriptions import read_inscription, reading_for
from fantasy_simulator.world_language.studies import saved_reading
from tests.support.study_day import FAILURES, verify_reading_retry
from tests.test_adventure_decisions import _ctx
from tests.test_crossroads import silver


@pytest.fixture(scope="module")
def initial():
    return new_crossroads().to_dict()


@pytest.fixture
def game(initial):
    return Simulator.from_dict(deepcopy(initial))


def notes(sim, reader="tess"):
    return [n for n in sim.world.get_events_by_kind("inscription_studied") if n.primary_actor_id == reader]


def test_an_absent_roster_and_an_explicit_empty_roster_have_different_contracts(initial):
    payload = deepcopy(initial)
    world = World.from_dict(payload["world"])
    assert not world.characters
    with pytest.raises(ValueError, match="unknown character"):
        World.from_dict(payload["world"], character_data=[])
    with pytest.raises(ValueError, match="unknown character"):
        Simulator.from_dict({**payload, "characters": []})
    restored = World.from_dict(payload["world"], character_data=payload["characters"])
    assert restored.get_character_by_id("tess").char_id == "tess"
    assert restored.to_dict(validate_characters=True) == world.to_dict()


def test_world_alone_rejects_a_forged_copy_before_writing_it(initial):
    world = World.from_dict(deepcopy(initial["world"]))
    note = world.get_events_by_kind("inscription_studied")[0]
    note.render_params["words"] = ["invented"]
    with pytest.raises(ValueError, match="inconsistent with the inscription"):
        world.to_dict()


def test_opening_letters_are_copied_on_site_and_viewing_is_free(game):
    before = deepcopy(game.to_dict())
    assert len(notes(game)) == len(notes(game, "ivo")) == 1
    assert notes(game)[0].absolute_day == 16
    for locale in ("ja", "en"):
        with use_locale(locale):
            ctx = _ctx("99", "")
            assert not _update_dirty_state_for_action("studies", game, ctx)
            assert saved_reading(notes(game)[0]).partial_gloss(locale) in ctx.out.text
            assert tr("study.cost") in ctx.out.text
            assert tr("invalid_input") in ctx.out.text
    assert game.to_dict() == before


def test_inspection_requires_a_local_readable_source_and_a_new_closure(game):
    world = game.world
    first, second = opening_surveys(game)
    assert [first.survey.route_id, second.survey.route_id] == ["route_001", "route_009"]
    tess = world.get_character_by_id(first.reader_id)
    tess.known_languages.clear()
    assert first not in study_options(game)
    tess.known_languages["sindral"] = 62
    before = deepcopy(game.to_dict())
    with pytest.raises(ValueError):
        study_inscription(game, replace(first, survey=second.survey))
    assert game.to_dict() == before
    note = study_inscription(game, first)
    assert game.elapsed_days == 31 and silver(game) == 3
    assert note.cause_event_ids == [notes(game)[0].record_id, first.survey.closure_event_id, first.arrival_id]
    assert world.get_event_by_id(first.arrival_id).primary_actor_id == first.reader_id
    assert not world.get_events_by_kind("route_reopened")
    assert opening_surveys(game) == [second]
    assert opening_repairs(game)[-1].order == first.survey
    late, = opening_repairs(game)[-1].waiting
    assert late.days_left == 15 and not late.in_time
    world.apply_route_blocked_change(first.survey.route_id, False, recording=game._world_change_recording())
    world.apply_route_blocked_change(first.survey.route_id, True, recording=game._world_change_recording())
    assert len(opening_repairs(game)) == 2
    assert opening_surveys(game)[0].survey.closure_event_id != first.survey.closure_event_id
    before = deepcopy(game.to_dict())
    with pytest.raises(ValueError):
        study_inscription(game, first)
    assert game.to_dict() == before
    assert Simulator.from_dict(before).to_dict() == before


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_crossroads_survey_can_change_the_actual_road_taken(game, locale):
    with use_locale(locale):
        ctx = _ctx("5", "3")
        play_opening(game, ctx)
        work, = game.world.get_events_by_kind("adventure_road_repaired")
        crossing, = game.world.get_events_by_kind("adventure_repaired_crossing")
        assert game.elapsed_days == 30 + 1 + 46
        assert silver(game) == 0
        assert notes(game, "ivo")[-1].render_params["survey"] == work.render_params["repair"]
        assert notes(game, "ivo")[-1].record_id in work.cause_event_ids
        assert "Eastwatch Tower" in ctx.out.text and crossing.primary_actor_id == "ivo"
        assert work.render_params["repair"]["route_id"] == "route_009"
        assert not [c for c in game.world.language_evolution_history if c.kind == "borrowing"]
        assert Simulator.from_dict(game.to_dict()).to_dict() == game.to_dict()


def test_blank_after_survey_keeps_the_note_but_never_authorizes_work(game):
    play_opening(game, _ctx("4", ""))
    assert game.elapsed_days == 31 and silver(game) == 3
    assert len(opening_repairs(game)) == 3
    assert not game.world.get_events_by_kind("adventure_road_repaired")
    assert len(notes(game)) == 2


def test_empty_studies_remain_visible_until_acknowledged(monkeypatch):
    sim = Simulator(World())
    ctx = _ctx()
    snapshots = []
    monkeypatch.setattr(ctx.inp, "pause", lambda: snapshots.append(ctx.out.text))
    assert not show_studies(sim, ctx)
    assert len(snapshots) == 1 and tr("study.none") in snapshots[0]
    assert not sim.elapsed_days


def test_time_stops_with_a_pending_choice(game, monkeypatch):
    old, _ = opening_surveys(game)
    play_opening(game, _ctx("1", ""))
    before = deepcopy(game.to_dict())
    assert game.get_pending_adventure_choices()
    assert not study_options(game)
    with pytest.raises(ValueError):
        study_inscription(game, old)
    ctx = _ctx()
    snapshots = []
    monkeypatch.setattr(ctx.inp, "pause", lambda: snapshots.append(ctx.out.text))
    assert not show_studies(game, ctx)
    assert len(snapshots) == 1
    item = game.world.assets.artifacts[notes(game)[0].render_params["artifact_id"]]
    assert item.inscription in snapshots[0]
    assert tr("auto_pause_pending_decision") in snapshots[0]
    assert render_event_record(notes(game)[0], world=game.world) in snapshots[0]
    assert game.to_dict() == before


def test_service_round_trip_does_not_leak_mutable_history_or_accept_forged_orders(game):
    api = FantasyAppService(game)
    command = {"command": "get_inscription_studies"}
    before = deepcopy(game.to_dict())
    result = api.handle_command(command).data
    assert result["cost_days"] == 1
    option = result["options"][0]
    assert "original" not in result["notes"][0]
    result["notes"][0]["words"].append("road")
    with pytest.raises(ValueError):
        api.handle_command({"command": "study_inscription", "option": dict(option, site_id="other")})
    with pytest.raises(ValueError, match="study option"):
        modified = dict(option, proficiency=float(option["proficiency"]))
        api.handle_command({"command": "study_inscription", "option": modified})
    assert game.to_dict() == before
    action = {"command": "study_inscription", "option": option}
    response = api.handle_command(action).data
    assert response["days_advanced"] == 1 and game.elapsed_days == 31
    latest = api.handle_command(command).data["notes"][-1]
    assert latest["record_id"] == response["record_id"]
    assert (option["clue_root"], latest["clue_root"]) == ("old", "old")
    assert option["arrival_id"] == latest["arrival_id"] == latest["causes"][-1]
    latest["survey"].clear()
    after = deepcopy(game.to_dict())
    with pytest.raises(ValueError):
        api.handle_command(action)
    assert game.to_dict() == after


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_the_clue_and_the_personal_arrival_are_visible_even_after_compaction(game, locale):
    from fantasy_simulator.ui.inscription_presenter import lesson_word
    with use_locale(locale):
        before = game.to_dict()
        tess, ivo = opening_surveys(game)
        assert (tess.clue_root, ivo.clue_root) == ("old", "close")
        arrival = game.world.get_event_by_id(ivo.arrival_id)
        expected = tr("study.local_clue", word=lesson_word(ivo.reading, "close"),
                      year=arrival.year, month=arrival.month, day=arrival.day)
        ctx = _ctx("")
        play_opening(game, ctx)
        assert expected in ctx.out.text and game.to_dict() == before
        study_inscription(game, ivo)
        play_opening(game, _ctx("1", "4"))
        game.world.year += 30
        compact_world_history(game.world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                              completed_adventure_recent_years=0)
        restored = Simulator.from_dict(game.to_dict())
        assert restored.world.get_event_by_id(ivo.arrival_id)
        ctx = _ctx("")
        assert not show_studies(restored, ctx)
        assert expected in ctx.out.text


def _hand_fragment_to_mira(game):
    tess, _ = opening_surveys(game)
    world = game.world
    mira = world.get_character_by_id("mira")
    mira.location_id = tess.site_id
    mira.known_languages = {"sindral": 62}
    recipient = AssetRef("character", mira.char_id)
    world.assets.move_artifact(tess.artifact_id, recipient, recipient, operation_id="tess-to-mira",
                               tick=game.elapsed_days, reason="transferred")
    return tess, mira


def test_incomplete_clues_need_a_personal_arrival_but_road_itself_is_sufficient(game):
    tess, mira = _hand_fragment_to_mira(game)
    partial, = [o for o in study_options(game) if o.reader_id == "mira"]
    assert partial.reading.words == {"old"} and partial.survey is None
    mira.known_languages[tess.reading.text.language_key] = 95
    direct = [o for o in study_options(game) if o.reader_id == "mira" and o.survey]
    assert direct and all(o.clue_root == "road" and o.arrival_id is None for o in direct)
    record = study_inscription(game, direct[0])
    assert record.render_params["clue_root"] == "road"
    assert Simulator.from_dict(game.to_dict()).to_dict() == game.to_dict()


def _start_summit_work(game, site_id, mira):
    site, owner = AssetRef("site", site_id), AssetRef("character", mira.char_id)
    game.world.assets.transfer_stock("moon_silver", site, site, owner, site, 3,
                                     operation_id="local-supply", tick=game.elapsed_days)
    order, other = available_repairs(game.world, [site_id])
    job = game.start_cargo_transport(mira.char_id, site_id, "moon_silver", 3, source_kind="site", repair=order)
    return job, other


def test_local_work_is_not_evidence_of_an_approach_to_another_closed_road(game):
    tess, mira = _hand_fragment_to_mira(game)
    job, other = _start_summit_work(game, tess.site_id, mira)
    game.advance_days(6)
    assert job.objective.cargo.state == "delivered"
    loaded = Simulator.from_dict(game.to_dict())
    assert available_repairs(loaded.world, [tess.site_id]) == [other]
    partial, = [o for o in study_options(loaded) if o.reader_id == mira.char_id]
    assert partial.reading.words == {"old"} and partial.survey is None


def test_guard_alone_is_not_a_road_clue(game, monkeypatch):
    tess, _ = opening_surveys(game)
    partial = replace(tess.reading, recognized_roots=frozenset({"guard"}))
    monkeypatch.setattr("fantasy_simulator.app.inscription_studies.ReadingSession.read", lambda *_: partial)
    assert study_options(game) and not opening_surveys(game)


@pytest.mark.parametrize("field", ["arrival_id", "clue_root", "no_survey", "legacy"])
def test_new_survey_matches_its_evidence_and_older_reports_still_load(game, field):
    tess, ivo = opening_surveys(game)
    note = study_inscription(game, tess)
    data = game.to_dict()
    stored = next(e for e in data["world"]["event_records"] if e["record_id"] == note.record_id)
    params = stored["render_params"]
    if field == "legacy":
        del params["arrival_id"], params["clue_root"]
        stored["cause_event_ids"].pop()
        assert Simulator.from_dict(data).to_dict() == data
        return
    if field == "arrival_id":
        params["arrival_id"] = stored["cause_event_ids"][-1] = ivo.arrival_id
    elif field == "clue_root":
        params[field] = "close"
    else:
        params["survey"] = None
    with pytest.raises(ValueError, match="arrival|clue"):
        Simulator.from_dict(data)


def _lesson(game, relation):
    play_opening(game, _ctx("1", "4"))
    teacher, pupil = (game.world.get_character_by_id(key) for key in ("tess", "mira"))
    pupil.known_languages.clear()
    pupil.location_id = teacher.location_id
    assert not [o for o in study_options(game) if o.pupil_id]
    if relation == "child":
        pupil.add_relation_tag("tess", "parent")
        teacher.add_relation_tag("mira", "child")
    else:
        teacher.add_relation_tag("mira", "mentor")
        pupil.add_relation_tag("tess", "disciple")
    lesson, = [o for o in study_options(game) if o.taught_root == "road"]
    return teacher, pupil, lesson


@pytest.mark.parametrize("relation", ["child", "disciple"])
def test_a_lesson_preserves_one_word_after_death_and_transfer(game, relation, tmp_path):
    teacher, pupil, lesson = _lesson(game, relation)
    pupil.location_id = "loc_ashenvale"
    with pytest.raises(ValueError):
        study_inscription(game, lesson)
    pupil.location_id = teacher.location_id
    note = study_inscription(game, lesson)
    assert note.secondary_actor_ids == [pupil.char_id]
    assert saved_reading(notes(game)[0]).words == {"old"}
    assert saved_reading(note).words == {"old", "road"}
    assert not any(o.taught_root == "road" for o in study_options(game))
    assert not pupil.known_languages
    mark_character_dead(teacher, game.world)
    recipient = AssetRef("character", pupil.char_id)
    game.world.assets.move_artifact(lesson.artifact_id, recipient, recipient,
                                    operation_id="inherit:copy", tick=game.elapsed_days, reason="transferred")
    game.world.year += 30
    compact_world_history(game.world, max_event_records=1, recent_years=0, max_completed_adventures=0,
                          completed_adventure_recent_years=0)
    path = str(tmp_path / "legacy.json")
    assert save_simulation(game, path)
    restored = load_simulation(path, restore_locale=False)
    assert restored.to_dict() == game.to_dict()
    assert not restored.world.get_character_by_id(teacher.char_id).alive
    item = restored.world.assets.artifacts[lesson.artifact_id]
    new_reader = restored.world.get_character_by_id(pupil.char_id)
    reading = reading_for(restored.world, item, new_reader)
    assert reading.words == {"road"} and reading.text == saved_reading(notes(restored)[0]).text
    another = restored.world.assets.artifacts[notes(restored, "ivo")[0].render_params["artifact_id"]]
    assert not reading_for(restored.world, another, new_reader).words
    choice, = [o for o in study_options(restored) if o.reader_id == pupil.char_id]
    new_note = study_inscription(restored, choice)
    assert note.record_id in new_note.cause_event_ids and new_note.year == note.year + 30
    assert saved_reading(new_note).words == {"road"}
    for locale in ("ja", "en"):
        with use_locale(locale):
            ctx = _ctx("")
            assert not show_studies(restored, ctx)
            assert teacher.name in ctx.out.text and pupil.name in ctx.out.text
            assert reading.partial_gloss(locale) in ctx.out.text


def test_a_reader_remembers_their_own_attested_words_on_this_source_only(game):
    world = game.world
    note = notes(game)[0]
    item = world.assets.artifacts[note.render_params["artifact_id"]]
    tess = world.get_character_by_id("tess")
    world.language_evolution_history.append(LanguageEvolutionRecord(
        world.year, "sindral", kind="lexical", payload={"root_key": "old", "form": "zzzzzzzzzz"},
    ))
    assert reading_for(world, item, tess).words == {"old"}
    assert not read_inscription(world, item, tess.known_languages).words
    assert saved_reading(note).words == {"old"}


def test_later_interpretation_is_separate_from_the_original_and_not_duplicated(game):
    original = saved_reading(notes(game)[0])
    play_opening(game, _ctx("1", "4"))
    assert _update_dirty_state_for_action("studies", game, _ctx("1"))
    assert game.elapsed_days == 77
    early, late = notes(game)
    assert original == saved_reading(early)
    assert saved_reading(late).words == original.words | {"road"}
    assert saved_reading(late).text == original.text
    assert not [o for o in study_options(game) if o.reader_id == "tess"]
    assert early.record_id in late.cause_event_ids


@pytest.mark.parametrize("field,value", [
    ("words", ["invented"]), ("words", [["old"]]), ("custody_operation", "crossroads:letter:ivo"),
    ("proficiency", True), ("proficiency", 100), ("taught_root", "old"), ("artifact_id", "missing"),
    ("survey", {}), ("original", {"surface": "forged"}), ("site_name_at_study", []),
])
def test_stored_interpretation_requires_its_original_custody_and_words(initial, field, value):
    data = deepcopy(initial)
    note = next(n for n in data["world"]["event_records"] if n["kind"] == "inscription_studied")
    note["render_params"][field] = value
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_history_shows_the_attested_name_and_text_beside_the_present_day_forms(game, locale):
    note = notes(game)[0]
    text = saved_reading(note).text
    name = game.world.location_name(note.location_id)
    assert note.render_params["site_name_at_study"] == name
    game.world.rename_location(note.location_id, "New Summit")
    game.world.language_evolution_history.append(LanguageEvolutionRecord(
        game.world.year, text.language_key, kind="lexical", payload={"root_key": "road", "form": "nana"},
    ))
    sim = Simulator.from_dict(game.to_dict())
    before = sim.to_dict()
    row = FantasyAppService(sim).handle_command({"command": "get_inscription_studies"}).data["notes"][0]
    assert row["site_name_now"] == "New Summit" and row["site_name_at_study"] == name
    assert row["surface"] == text.surface != row["modern_surface"]
    change = row["language_changes"][-1]
    assert change["kind"] == "lexical" and change["year"] == sim.world.year
    assert change["cause_event_id"] is None and change["after"] == row["modern_surface"]
    with use_locale(locale):
        ctx = _ctx("")
        assert not show_studies(sim, ctx)
        assert text.surface in ctx.out.text
        assert tr("study.modern", year=sim.world.year, text=row["modern_surface"]) in ctx.out.text
        assert tr("study.renamed", original=name, current="New Summit") in ctx.out.text
    assert before == sim.to_dict()


def test_legacy_reading_does_not_assign_todays_name_to_an_undated_place_label(initial):
    data = deepcopy(initial)
    note = next(n for n in data["world"]["event_records"] if n["kind"] == "inscription_studied")
    del note["render_params"]["site_name_at_study"]
    sim = Simulator.from_dict(data)
    assert sim.to_dict() == data
    ctx = _ctx("")
    assert not show_studies(sim, ctx)
    current = sim.world.location_name(note["location_id"])
    assert tr("study.site_today", current=current) in ctx.out.text


def test_a_second_holding_cannot_use_the_receipt_for_the_first(game):
    play_opening(game, _ctx("1", "4"))
    key = notes(game)[0].render_params["artifact_id"]
    ledger = game.world.assets
    for actor in ["mira", "tess"]:
        recipient = AssetRef("character", actor)
        ledger.move_artifact(key, recipient, recipient, operation_id=f"handoff:{actor}",
                             tick=game.elapsed_days, reason="transferred")
        game.advance_days(1)
    later = study_inscription(game, next(o for o in study_options(game) if o.reader_id == "tess"))
    data = game.to_dict()
    assert Simulator.from_dict(data).to_dict() == data
    report = next(n for n in data["world"]["event_records"] if n["record_id"] == later.record_id)
    report["render_params"]["custody_operation"] = notes(game)[0].render_params["custody_operation"]
    with pytest.raises(ValueError, match="custody"):
        Simulator.from_dict(data)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_other_road_leaves_a_loan_in_the_same_year_as_the_original(game, locale):
    def read(sim):
        result = FantasyAppService(sim).handle_command({"command": "get_inscription_studies"})
        return {row["reader_id"]: row for row in result.data["notes"]}

    original = read(game)["tess"]
    play_opening(game, _ctx("2", "4"))
    sim = Simulator.from_dict(game.to_dict())
    before = sim.to_dict()
    records = read(sim)
    note = records["tess"]
    assert note["surface"] == original["surface"]
    assert note["words"] == original["words"]
    assert records["ivo"]["language_changes"] == []
    changes = note["language_changes"]
    assert changes[0]["before"] == original["surface"]
    for older, newer in zip(changes, changes[1:]):
        assert older["after"] == newer["before"]
    loan = changes[-1]
    assert loan["year"] == original["year"] and loan["kind"] == "borrowing"
    assert loan["after"] == note["modern_surface"]
    event = sim.world.get_event_by_id(loan["cause_event_id"])
    assert event.kind == "route_reopened"
    with use_locale(locale):
        ctx = _ctx("")
        assert not show_studies(sim, ctx)
        assert tr("study.change.borrowing") in ctx.out.text
        assert render_event_record(event, world=sim.world) in ctx.out.text
        assert loan["before"] in ctx.out.text and loan["after"] in ctx.out.text
    assert before == sim.to_dict()


def test_comparison_ignores_unrelated_words_and_later_scheduled_sounds(game):
    world = game.world
    original = saved_reading(notes(game)[0]).text
    api = FantasyAppService(game)
    request = {"command": "get_inscription_studies"}
    before = api.handle_command(request).data["notes"][0]
    world.language_evolution_history.extend([
        LanguageEvolutionRecord(world.year, original.language_key, kind="lexical",
                                payload={"root_key": "merchant", "form": "nana"}),
        LanguageEvolutionRecord(world.year + 1, original.language_key, source_token="a", target_token="e"),
    ])
    assert api.handle_command(request).data["notes"][0] == before


def test_author_can_recall_a_whole_translation_after_grammar_drift_but_another_reader_cannot(game):
    world = game.world
    ivo = world.get_character_by_id("ivo")
    ivo.known_languages = {"aethic_common": 90}
    option = next(o for o in study_options(game) if o.reader_id == "ivo" and o.survey is None)
    note = study_inscription(game, option)
    assert saved_reading(note).proficiency == 90
    world.language_evolution_history.append(LanguageEvolutionRecord(
        world.year, "aethic_common", kind="morphology", payload={"morpheme_key": "PST", "form": "zzz"},
    ))
    world = Simulator.from_dict(game.to_dict()).world
    item = world.assets.artifacts[option.artifact_id]
    author = world.get_character_by_id("ivo")
    stranger = world.get_character_by_id("tess")
    stranger.known_languages = dict(author.known_languages)
    reading = reading_for(world, item, stranger)
    assert reading.words == option.reading.words and reading.proficiency < 75
    assert reading_for(world, item, author).proficiency == 90
    another = replace(item, artifact_id="other-copy")
    assert reading_for(world, another, author).proficiency < 75
    author.known_languages.clear()
    assert reading_for(world, item, author).proficiency < 75
    assert reading_for(world, item, author).words == option.reading.words


@pytest.mark.parametrize("method", FAILURES)
def test_interrupted_reading_can_be_retried(game, method, monkeypatch):
    option = opening_surveys(game)[1]
    verify_reading_retry(game, lambda g: study_inscription(g, option), method, monkeypatch)


def test_no_free_notes_when_time_cannot_move(game, monkeypatch):
    option = opening_surveys(game)[0]
    before = deepcopy(game.to_dict())
    monkeypatch.setattr(game, "advance_until_decision", lambda count: 0)
    with pytest.raises(ValueError, match="exactly one day"):
        study_inscription(game, option)
    assert game.to_dict() == before


def test_another_workers_road_opens_and_consumes_silver_just_once_after_retry(game, monkeypatch):
    tess, _ = opening_surveys(game)
    mira = game.world.get_character_by_id("mira")
    mira.location_id = tess.site_id
    job, other = _start_summit_work(game, tess.site_id, mira)
    game.advance_days(2)
    assert job.objective.cargo.state == "in_transit"
    option = next(o for o in study_options(game) if o.reader_id == "ivo")
    verify_reading_retry(game, lambda g: study_inscription(g, option), "_run_adventure_phase", monkeypatch)
    assert job.objective.cargo.state == "delivered"
    assert available_repairs(game.world, [tess.site_id]) == [other]


def test_overflow_after_annual_retention_keeps_the_approach_a_reader_cited(game, tmp_path):
    option = opening_surveys(game)[0]
    assert option.arrival_id
    note = study_inscription(game, option)
    game.advance_days(50)
    world = game.world
    compact_world_history(world, max_completed_adventures=0, max_event_records=1, recent_years=-1)
    assert not world.completed_adventures
    assert Simulator.from_dict(game.to_dict()).to_dict() == game.to_dict()
    world.MAX_EVENT_RECORDS = 1
    noise = game._record_world_event("news", kind="meeting")
    game._record_world_event("more news", kind="meeting")
    assert world.get_event_by_id(noise.record_id) is None
    assert world.get_event_by_id(option.arrival_id) is not None
    assert world.get_event_by_id(note.record_id).cause_event_ids == note.cause_event_ids
    path = str(tmp_path / "after-overflow.json")
    assert save_simulation(game, path)
    loaded = load_simulation(path, restore_locale=False)
    assert loaded.to_dict() == game.to_dict()


@pytest.mark.parametrize("origin,target,actor", [
    ("loc_thornwood", None, "mira"),
    (None, "local", "mira"),
    ("local", "local", "mira"),
    ("missing", "local", "mira"),
    ("loc_thornwood", "loc_thornwood", "mira"),
    ("loc_thornwood", "local", "ivo"),
])
def test_a_journey_needs_the_readers_own_two_distinct_known_endpoints(game, origin, target, actor):
    tess, mira = _hand_fragment_to_mira(game)
    site = tess.site_id
    game._record_world_event("journey", kind="journey", location_id=site, primary_actor_id=actor, render_params={
        "from_location_id": site if origin == "local" else origin,
        "to_location_id": site if target == "local" else target,
    })
    assert not [o for o in study_options(game) if o.survey and o.reader_id == mira.char_id]


def test_one_journey_report_proves_both_ends_and_bad_edits_cannot_be_saved(game):
    tess, mira = _hand_fragment_to_mira(game)
    trip = game._record_world_event(
        "travel", kind="journey", location_id=tess.site_id, primary_actor_id=mira.char_id,
        render_params={"from_location_id": "loc_thornwood", "to_location_id": tess.site_id},
    )
    survey = next(o for o in study_options(game) if o.survey and o.reader_id == mira.char_id)
    assert survey.arrival_id == trip.record_id and "approach_id" not in survey.to_dict()
    note = study_inscription(game, survey)
    assert note.cause_event_ids.count(trip.record_id) == 1
    assert Simulator.from_dict(game.to_dict()).to_dict() == game.to_dict()
    trip.render_params["from_location_id"] = "missing"
    with pytest.raises(ValueError, match="arrival|location|journey"):
        game.to_dict()
