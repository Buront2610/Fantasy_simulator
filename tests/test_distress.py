"""Both halves of a foreign message matter, even if nobody can translate it."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.relief import rescue_calls
from fantasy_simulator.chronicles.grammar import scribal_grammar
from fantasy_simulator.i18n import use_locale
from fantasy_simulator.language.grammar_schema import UtteranceFrame
from fantasy_simulator.language.syntax import linearize
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_crossroads import play_opening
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
    yes = next(s for s in note["clauses"] if "Ironvein Mine" in s)
    no = next(s for s in note["clauses"] if "Eastwatch Tower" in s)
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
    ("clauses", ["in town", "not in town"]), ("negative", "wrong"), ("waiting", TOWER),
    ("cursor", True), ("language", "sindral"), ("signs", {MINE: "One", "missing": "Two"}),
])
def test_a_rewritten_message_is_not_evidence(sim, key, value):
    report(sim).render_params["distress"][key] = value
    with pytest.raises(ValueError):
        sim.to_dict()
