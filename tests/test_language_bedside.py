"""An event can change the words used to interpret its own two accounts."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.app.medicine import medicine_plans, start_medicine_plan
from fantasy_simulator.app.medicine_opening import MONASTERY, TOWN, new_medicine
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.chronicles.word_clues import recognize
from fantasy_simulator.language.grammar_schema import UtteranceFrame
from fantasy_simulator.language.innovation_rules import LanguageInnovation
from fantasy_simulator.language.loan_history import loan_at
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_presenter import show_citations
from fantasy_simulator.world_language.innovations import apply_innovations
from tests.test_adventure_decisions import _ctx


def _deliver(*, index=2, carrier=90, listener=90):
    sim = new_medicine()
    world = sim.world
    world.get_character_by_id("luin").known_languages["quenic"] = carrier
    world.get_character_by_id("rowan").known_languages["aethic_common"] = listener
    request, = world.get_events_by_kind("medicine_requested")
    start_medicine_plan(sim, medicine_plans(sim, request.record_id)[index])
    sim.advance_days(42)
    return sim


def test_communities_and_their_writers_speak_the_same_language_at_home():
    world = new_medicine().world
    assert world.get_character_by_id("selka").known_languages == {"quenic": 90, "aethic_common": 45}
    assert world.get_character_by_id("rowan").known_languages == {"aethic_common": 90}
    courier = world.get_character_by_id("luin")
    courier.location_id = TOWN
    courier.known_languages = {}
    world._ensure_character_language_knowledge(courier)
    assert courier.known_languages["quenic"] == 90
    courier.known_languages = {"sindral": 22}
    world._ensure_character_language_knowledge(courier)
    assert courier.known_languages == {"sindral": 22}


def test_tablets_use_the_pre_loan_words_in_their_own_syntax_and_only_one_word_travels():
    sim = _deliver()
    world = sim.world
    event, = world.get_events_by_kind("adventure_medicine_given")
    grammar = scribal_grammar(world)
    history = world.language_evolution_history
    cursor, = [i for i, c in enumerate(history, 1) if c.cause_event_id == event.record_id]
    loan = loan_at(grammar, cursor)
    assert loan.change.language_key == "aethic_common" and loan.source.language_key == "quenic"
    assert loan.previous.surface != loan.change.payload["form"]
    assert len(event.tablets) == 2 and not apply_innovations(world, event, "aethic_common")
    for tablet in event.tablets:
        assert tablet.cursor < cursor
        text = read_text(grammar, tablet, event.year)
        roots = [r for token in text.tokens for r in token.root_keys]
        first = roots.index("with_tool") < roots.index("remedy")
        assert first == (grammar.syntax(tablet.language_key).adposition == "pre")
        expected = loan.source if tablet.site_id == MONASTERY else loan.previous
        assert grammar.lexeme(tablet.language_key, "remedy", cursor=tablet.cursor).surface == expected.surface
        assert expected.surface in tablet.surface
    world.get_character_by_id("luin").known_languages = {"sindral": 90}
    world.get_character_by_id("rowan").known_languages = {}
    state = sim.to_dict()
    assert Simulator.from_dict(deepcopy(state)).to_dict() == state


@pytest.mark.parametrize("kwargs", [dict(index=3), dict(carrier=34), dict(listener=34)])
def test_no_contact_from_late_delivery_or_speakers_who_cannot_name_the_dose(kwargs):
    world = _deliver(**kwargs).world
    assert not any(c.cause_key == "adventure_medicine_given" for c in world.language_evolution_history)
    kind = "adventure_medicine_missed" if "index" in kwargs else "adventure_medicine_given"
    event, = world.get_events_by_kind(kind)
    assert "medicine_speech" not in event.render_params and len(event.tablets) == 2


def test_sound_change_preserves_a_loan_but_replacement_ends_it_and_an_old_note_stays_true():
    sim = _deliver(carrier=35, listener=35)
    world = sim.world
    event, = world.get_events_by_kind("adventure_medicine_given")
    world.year += 300
    actor = world.get_character_by_id("selka")
    actor.known_languages = {"aethic_common": 90}
    key = Key(event.record_id, MONASTERY)
    excavate(sim, next(plan for plan in excavation_options(sim, actor.char_id) if plan.key == key))
    history = world.language_evolution_history
    cursor = len(history)
    sound = Change(world.year, "aethic_common", "o", "a")
    assert world._apply_language_evolution_record(sound)
    history.append(sound)
    reading = preview(sim, key, actor.char_id)
    assert set(reading.known) == {"remedy"} and reading.unknown
    assert reading.clues["remedy"].transfers == (cursor,)
    assert reading.clues["remedy"].modern != reading.forms["remedy"]
    ctx = _ctx()
    show_citations(world, Archive.current(world), reading, ctx)
    assert reading.forms["remedy"] in ctx.out.text and reading.clues["remedy"].modern in ctx.out.text
    note = study(sim, key, actor.char_id)
    assert not note.render_params["chronicle"]["published"]
    assert key.source_id not in note.cause_event_ids
    history.append(Change(world.year, "aethic_common", kind="lexical",
                          payload={"root_key": "remedy", "form": reading.clues["remedy"].modern}))
    after = preview(sim, key, actor.char_id)
    assert "remedy" not in after.clues and note.record_id in after.citations
    state = sim.to_dict()
    assert Simulator.from_dict(deepcopy(state)).to_dict() == state
    forged = deepcopy(state)
    receipt = next(e for e in forged["world"]["event_records"] if e["record_id"] == note.record_id)
    receipt["render_params"]["chronicle"]["clues"]["remedy"]["transfers"] = [cursor + 1]
    with pytest.raises(ValueError):
        Simulator.from_dict(forged)


def test_an_unrelated_homograph_does_not_cross_the_family_boundary():
    world = new_medicine().world
    grammar = scribal_grammar(world)
    old = grammar.lexeme("quenic", "remedy")
    history = world.language_evolution_history
    history.append(Change(world.year, "aethic_common", kind="lexical",
                          payload={"root_key": "remedy", "form": old.surface}))
    grammar = scribal_grammar(world)
    args = grammar, old, {"aethic_common": 90}, world.year, len(history), len(history) - 1
    assert recognize(*args, legacy=True)
    assert not recognize(*args)


def test_unpaired_instruments_and_unrelated_lessons_are_rejected():
    with pytest.raises(ValueError):
        UtteranceFrame("test", "fight", {"agent": "soldier", "instrument": "remedy"})
    rule = LanguageInnovation("adventure_medicine_given", "borrowing", 1, {"root_key": "salt"})
    with pytest.raises(ValueError, match="remedy"):
        rule.validate({"aethic_common"}, {"salt", "remedy"})
