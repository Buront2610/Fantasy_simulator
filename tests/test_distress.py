"""Both halves of a foreign message matter, even if nobody can translate it."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.relief import rescue_calls, start_rescue
from fantasy_simulator.app.watch import advance_until_watch, tracked_journeys
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.grammar import scribal_grammar
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.language.grammar_schema import UtteranceFrame
from fantasy_simulator.language.syntax import linearize
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.distress import show_message
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_watch import show_watch, watch_lines
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.directions import matching_word
from tests.test_adventure_decisions import _ctx


MINE = "loc_ironvein_mine"
TOWER = "loc_eastwatch_tower"


def _opening():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "4"))
    return sim


@pytest.fixture(scope="module")
def morning():
    with use_locale("ja"):
        return _opening().to_dict()


@pytest.fixture
def sim(morning):
    return Simulator.from_dict(deepcopy(morning))


def report(sim):
    call, = rescue_calls(sim)
    return sim.world.get_event_by_id(call.report_id)


def test_distress_uses_the_language_and_both_road_signs_on_the_day_of_the_injury(sim):
    event = report(sim)
    note = event.render_params["distress"]
    assert note["language"] == "khazic" and note["waiting"] == MINE
    assert set(note["signs"]) == {MINE, TOWER}
    assert note["signs"] == {MINE: "Ironvein Mine", TOWER: "Eastwatch Tower"}
    assert note["endonyms"] == {MINE: "Thorkazdum", TOWER: "Ashuford"}
    assert sim.world.location_endonym(MINE) == "Thorkazdom"
    yes = next(s for s in note["clauses"] if note["endonyms"][MINE] in s)
    no = next(s for s in note["clauses"] if note["endonyms"][TOWER] in s)
    assert note["negative"] in no.split() and note["negative"] not in yes.split()
    assert all("Ivo" in s and "イヴォ" not in s for s in note["clauses"])
    with use_locale("en"):
        assert report(_opening()).render_params["distress"]["clauses"] == note["clauses"]
    sim.world.get_character_by_id("ivo").known_languages.clear()
    sim.world.rename_location(TOWER, "New Tower")
    assert report(Simulator.from_dict(sim.to_dict())).render_params["distress"] == note


@pytest.mark.parametrize("genitive,adposition,expected", [
    ("noun_gen", "pre", ["at", "road", "Keep"]),
    ("gen_noun", "pre", ["at", "Keep", "road"]),
    ("noun_gen", "post", ["road", "Keep", "at"]),
    ("gen_noun", "post", ["Keep", "road", "at"]),
])
def test_marker_goes_around_the_whole_road_name(sim, genitive, adposition, expected):
    frame = UtteranceFrame("lost", "be", {"theme": "$person", "adposition": "at", "place": "road",
                                          "place_gen": "$sign"}, tense="present")
    syntax = scribal_grammar(sim.world).syntax("khazic", year=sim.world.year)
    syntax = replace(syntax, clause_order="SVO", adposition=adposition, genitive_order=genitive)
    parts = linearize(frame, syntax, {"person": "Ivo", "sign": "Keep"})
    assert [w.root for w in parts][-3:] == expected


@pytest.mark.parametrize("key,value", [
    ("endonyms", {TOWER: "other"}), ("endonyms", {TOWER: "Ashuford", MINE: "Durgrizum"}),
    ("clauses", ["in town", "not in town"]), ("negative", "wrong"), ("waiting", TOWER),
    ("cursor", True), ("language", "sindral"), ("signs", {MINE: "One", "missing": "Two"}),
])
def test_a_rewritten_message_is_not_evidence(sim, key, value):
    report(sim).render_params["distress"][key] = value
    with pytest.raises(ValueError):
        sim.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_roads_are_legible_even_without_an_interpreter_and_cancelling_is_free(sim, locale):
    with use_locale(locale):
        sim.world.rename_location(TOWER, "New Beacon")
        before = deepcopy(sim.to_dict())
        service = FantasyAppService(sim)
        call, = service.handle_command({"command": "get_rescue_calls"}).to_dict()["data"]["calls"]
        note = call["message"]
        assert note["readings"] == [] and {"waiting", "negative"}.isdisjoint(note)
        assert note["days"] == 2 and [s["site_id"] for s in note["signs"]] == [TOWER, MINE]
        assert not show_watch(sim, _ctx("6", "3", ""))
        ctx = _ctx("6", "3", "1", "")
        assert not show_watch(sim, ctx)
        assert all(clause in ctx.out.text for clause in note["clauses"])
        assert all(x in ctx.out.text for x in ("New Beacon", "34", "36", "38", tr("signal.unread")))
        assert "Thorkazdum" in ctx.out.text and "Thorkazdom" in ctx.out.text
        assert "signal." not in ctx.out.text
        assert sim.to_dict() == before


@pytest.mark.parametrize("site,day,home,saved", [(MINE, 34, 59, 2), (TOWER, 38, 63, -2)])
def test_identical_report_and_route_change_the_search_not_the_journey(sim, site, day, home, saved):
    service = FantasyAppService(sim)
    call, = service.handle_command({"command": "get_rescue_calls"}).to_dict()["data"]["calls"]
    result = service.handle_command(dict(command="start_rescue", plan=call["plans"][0], first_exit_id=site))
    key = result.to_dict()["data"]["adventure_id"]
    sent = Simulator.from_dict(sim.to_dict())
    sent.advance_days(30)
    run = sent.world.get_adventure_by_id(key)
    assert run.state == "exploring" and run.objective.first_exit_id == site
    assert run.schedule.next_step_tick - run.schedule.last_tick == 6 - saved
    assert tr("signal.sent", site=sent.world.location_name(site)) in watch_lines(sent)
    camp = Simulator.from_dict(sent.to_dict())
    assert advance_until_watch(camp, 360)["days_advanced"] == day - 30
    event, = camp.world.get_events_by_kind("adventure_rescued")
    assert event.render_params["road_search"] == dict(report_id=call["report_id"], first_exit_id=site, saved=saved)
    assert call["report_id"] in event.cause_event_ids and event.tablets
    assert "mimru" in " ".join(watch_lines(camp))
    back = Simulator.from_dict(camp.to_dict())
    assert advance_until_watch(back, 360)["days_advanced"] == home - day
    assert back.world.get_adventure_by_id(key).objective.status == "completed"
    compact_world_history(back.world, max_event_records=1, recent_years=0, max_completed_adventures=0)
    later = Simulator.from_dict(back.to_dict()).world
    assert later.get_event_by_id(call["report_id"]).render_params["distress"]["negative"] == "mimru"
    assert later.get_event_by_id(event.record_id).render_params["road_search"]["saved"] == saved


def test_a_road_reopening_changed_the_spoken_name_and_the_written_word_for_at(sim):
    signal = report(sim)
    plan = rescue_calls(sim)[0].plans[0]
    start_rescue(sim, plan, first_exit_id=MINE)
    sim.advance_days(34)
    world = sim.world
    event, = world.get_events_by_kind("adventure_rescued")
    grammar = scribal_grammar(world)
    assert len(event.tablets) == 3
    comparisons = {t.language_key: matching_word(grammar, signal, t, event.year) for t in event.tablets}
    assert comparisons["sindral"] is None and comparisons["aethic_common"] is None
    change = comparisons["khazic"]
    assert (change.before, change.after) == ("dokthuk", "dokthok")
    record = world.language_evolution_history[change.cursor - 1]
    cause = world.get_event_by_id(record.cause_event_id)
    assert (record.source_token, record.target_token) == ("u", "o")
    assert cause.kind == "route_reopened" and cause.location_id == MINE
    assert signal.absolute_day < cause.absolute_day < event.absolute_day
    world.rename_location(event.location_id, "New Name")
    item = Archive.current(world).originals[Key(event.record_id, "loc_frostpeak_summit")]
    for locale in ("ja", "en"):
        with use_locale(locale):
            ctx = _ctx()
            show_message(world, grammar, item, ctx)
            route = tr("events.route_reopened.summary", from_location="Ironvein Mine", to_location="Stormwatch Keep")
            assert route in ctx.out.text and "New Name" not in ctx.out.text
            assert "Thorkazdum" in ctx.out.text and "dokthok" in ctx.out.text


def test_translator_needs_both_languages_and_must_be_present_and_fit(sim):
    mira = sim.world.get_character_by_id("mira")
    tess = sim.world.get_character_by_id("tess")
    tess.known_languages["khazic"] = 35
    readings = rescue_calls(sim)[0].message.readings
    assert [(r.leader_id, r.reader_id) for r in readings] == [("tess", "tess")]
    tess.location_id = mira.location_id
    tess.known_languages["sindral"] = 34
    assert not any(r.leader_id == "mira" for r in rescue_calls(sim)[0].message.readings)
    tess.known_languages["sindral"] = 35
    ctx = _ctx("6", "3", "1", "")
    assert not show_watch(sim, ctx)
    assert tr("signal.reading", reader=tess.name, negative="mimru", site="Ironvein Mine") in ctx.out.text
    tess.injury_status = "injured"
    assert not rescue_calls(sim)[0].message.readings


def test_the_note_can_be_misread_and_understanding_it_does_not_prevent_injury(sim):
    ctx = _ctx("6", "3", "2", "2")
    assert show_watch(sim, ctx)
    run, = tracked_journeys(sim)
    assert run.character_id == "tess" and run.objective.first_exit_id == MINE
    assert advance_until_watch(sim, 360)["days_advanced"] == 40
    assert sim.world.get_character_by_id("tess").injury_status != "none"
    assert not sim.world.get_events_by_kind("adventure_rescued")
    assert tr("signal.interrupted") in watch_lines(sim)


@pytest.mark.parametrize("exit_id", ["", "missing", [], 1, False, None])
def test_only_real_signs_on_this_report_can_be_ordered(sim, exit_id):
    service = FantasyAppService(sim)
    plan = rescue_calls(sim)[0].plans[0]
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError):
        service.handle_command(dict(command="start_rescue", plan=plan.to_dict(), first_exit_id=exit_id))
    assert sim.to_dict() == before


@pytest.mark.parametrize("field", ["chosen", "sign", "duration", "receipt", "missing"])
def test_search_orders_and_outcomes_must_agree_with_the_archived_report(sim, field):
    run = start_rescue(sim, rescue_calls(sim)[0].plans[0], first_exit_id=MINE)
    start = sim.world.get_event_by_id(run.related_event_ids[0])
    if field == "chosen":
        run.objective.first_exit_id = TOWER
    elif field == "sign":
        start.render_params["first_exit_id"] = TOWER
    elif field == "duration":
        start.render_params["search_days"] = True
    else:
        sim.advance_days(59)
        event, = sim.world.get_events_by_kind("adventure_rescued")
        if field == "receipt":
            event.render_params["road_search"]["saved"] = -2
        else:
            del event.render_params["road_search"]
    with pytest.raises(ValueError):
        sim.to_dict()
