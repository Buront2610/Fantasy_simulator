"""A rediscovered word needs both a local lesson and a speaker to take it farther."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.teaching import teach, teaching_options
from fantasy_simulator.chronicles.archive import Archive
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.chronicles.word_routes import Usage
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.language.loan_history import loan_at
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_teaching import choose_lesson
from fantasy_simulator.ui.chronicle_words import entries, show_history
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_circulation import two_desks
from tests.test_chronicle_word_routes import CITY, COMMON, EAST, TOWN, journey, study_receipt


def _plans(sim, root):
    return {p.site: p for p in teaching_options(sim) if p.lesson.root == root}


def _teachers():
    sim, key = study_receipt()
    second = sim.world.characters[1]
    journey(sim, second, TOWN)
    second.known_languages = {COMMON: 86}
    return sim, key


def test_a_teacher_revives_a_stem_locally_and_the_two_records_of_its_return_preserve_the_disagreement():
    sim, key = _teachers()
    world = sim.world
    original = Archive.current(world).originals[key].tablet
    lesson = teach(sim, _plans(sim, "salt")[CITY])
    assert set(_plans(sim, "salt")) == {TOWN}
    assert world.language_evolution_history[-1].payload["taught_at"] == CITY
    assert lesson.render_params["lesson"]["site"] == CITY
    grammar = scribal_grammar(world)
    usage = Usage.current(world)
    assert usage.at_site(grammar, COMMON, CITY).lexeme(COMMON, "salt").surface == "gew"
    assert usage.at_site(grammar, COMMON, TOWN).lexeme(COMMON, "salt").surface == "not"
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()
    event = journey(sim, world.characters[0], TOWN)
    assert event.render_params["word_passage"]["words"] == {lesson.record_id: lesson.record_id}
    sent, received = event.tablets
    assert "fugew" in sent.surface and "funot" in received.surface
    assert not _plans(sim, "salt")
    assert Archive.current(world).originals[key].tablet == original
    assert Usage.current(world).itinerary(len(world.language_evolution_history), TOWN) == [lesson, event]
    world.advance_time(200)
    compact_world_history(world, max_event_records=1, recent_years=0)
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


def test_two_towns_can_independently_reteach_a_word_and_each_replaces_the_form_still_spoken_there():
    sim, _ = _teachers()
    world = sim.world
    first = teach(sim, _plans(sim, "salt")[CITY])
    second = teach(sim, _plans(sim, "salt")[TOWN])
    assert first.render_params["lesson"]["previous"] == second.render_params["lesson"]["previous"] == "not"
    assert not _plans(sim, "salt")
    grammar = scribal_grammar(world)
    cursor = len(world.language_evolution_history)
    loan = loan_at(grammar, cursor)
    assert loan.previous.surface == "not"
    assert loan.change.payload["previous_limit"] == str(cursor - 2)
    # Both local entries have the same spelling, but cite different teachers.
    assert Usage.current(world).at_site(grammar, COMMON, CITY).lexeme(COMMON, "salt").introduced != (
        Usage.current(world).at_site(grammar, COMMON, TOWN).lexeme(COMMON, "salt").introduced)
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


def test_one_visitor_can_carry_two_taught_nouns_and_only_subsequent_tablets_use_both():
    sim, _, _, author, teacher = two_desks()
    teacher.known_languages[COMMON] = 90
    journey(sim, author, TOWN)
    lessons = [teach(sim, _plans(sim, root)[TOWN]) for root in ("load", "market")]
    author.known_languages[COMMON] = 90
    event = journey(sim, author, CITY)
    assert event.render_params["word_passage"]["words"] == {e.record_id: e.record_id for e in lessons}
    sent, received = event.tablets
    assert "nugogleaf" in sent.surface and "nare" in sent.surface
    assert "nugoggu" in received.surface and "wick" in received.surface
    assert set(dict(received.retained)) == {"load", "market"}
    assert read_text(scribal_grammar(sim.world), received, event.year).surface == received.surface
    later = journey(sim, author, EAST)
    assert "nugogleaf" in later.tablets[0].surface and "nare" in later.tablets[0].surface
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_the_teacher_sees_the_scope_and_the_dictionary_lists_both_modern_forms(locale):
    sim, _ = _teachers()
    world = sim.world
    with use_locale(locale):
        plan = _plans(sim, "salt")[CITY]
        before = deepcopy(sim.to_dict())
        ctx = _ctx("1", "")
        assert not choose_lesson(sim, ctx, Archive.current(world), plans=[plan])
        assert tr("chronicle.local_lesson", site=world.location_name(CITY), language="Aethic Common") in ctx.out.text
        assert before == sim.to_dict()
        teach(sim, plan)
        archive = Archive.current(world)
        entry = next(e for e in entries(world, archive) if e.root == "salt")
        assert world.location_name(CITY) in entry.title
        ctx = _ctx()
        show_history(world, archive, entry, ctx)
        assert world.location_name(TOWN) in ctx.out.text
        assert "gew" in ctx.out.text and "not" in ctx.out.text


@pytest.mark.parametrize("change", ["town", "missing", "lesson", "future", "wrong", "no_prior"])
def test_a_lesson_must_match_the_local_dictionary_before_it_was_taught(change):
    sim, _ = _teachers()
    teach(sim, _plans(sim, "salt")[CITY])
    last = teach(sim, _plans(sim, "salt")[TOWN])
    data = sim.to_dict()
    world = data["world"]
    event = next(e for e in world["event_records"] if e["record_id"] == last.record_id)
    loan = world["language_evolution_history"][-1]["payload"]
    if change == "town":
        loan["taught_at"] = CITY
    elif change == "missing":
        del world["language_evolution_history"][-2]["payload"]["taught_at"]
    elif change == "lesson":
        event["render_params"]["lesson"]["site"] = EAST
    elif change == "future":
        loan["previous_limit"] = str(len(world["language_evolution_history"]))
    elif change == "wrong":
        loan["previous_limit"] = "0"
    else:
        del loan["previous_limit"]
    with pytest.raises(ValueError):
        Simulator.from_dict(data)
