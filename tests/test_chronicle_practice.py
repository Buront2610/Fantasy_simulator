"""An endangered dialect can leave home, survive in a family and unlock old writing."""

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_dialects import show_dialect
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.practice import practice_dialects
from tests.test_adventure_decisions import _ctx
from tests.test_language_arrivals import _arrive
from tests.test_regional_dialects import ABBEY, COAST, found


def years(sim, count):
    for _ in range(count):
        sim.world.year += 1
        sim._age_characters()


def milestones(world):
    return [e for e in world.event_records if "practice" in e.render_params]


def test_fifteen_conversations_turn_an_excavated_quote_from_a_trace_into_an_independent_translation():
    sim, _, foundation, key = found()
    world = sim.world
    reader, partner, _ = world.characters
    third = _arrive(sim, 2, 1051, ABBEY, language="khazic")
    original = third.tablets[0]
    world.year += 200
    plan = next(p for p in excavation_options(sim, reader.char_id) if p.key.source_id == third.record_id)
    excavate(sim, plan)
    years(sim, 6)
    assert reader.known_languages[key] == 30 and not milestones(world)
    assert preview(sim, plan.key, reader.char_id).method == "trace"
    resumed = Simulator.from_dict(sim.to_dict())
    for game in (sim, resumed):
        years(game, 1)
        reading = preview(game, plan.key, reader.char_id)
        assert not reading.unknown and reading.method == "roles"
        assert game.world.get_character_by_id(partner.char_id).known_languages[key] == 45
        years(game, 8)
        assert preview(game, plan.key, reader.char_id).method == "fluent"
        publication = study(game, plan.key, reader.char_id)
        assert publication.render_params["chronicle"]["published"]
    assert sim.to_dict() == resumed.to_dict()
    assert reader.known_languages[key] == 75 and partner.known_languages[key] == 85
    compact_world_history(world, max_event_records=1, recent_years=0)
    restored = Simulator.from_dict(sim.to_dict()).world
    assert restored.get_event_by_id(third.record_id).tablets[0] == original
    records = milestones(restored)
    assert [e.year for e in records] == [1258, 1258, 1264, 1266, 1266]
    assert all(e.cause_event_ids == [foundation.record_id] for e in records)
    first = records[0]
    assert records[1].primary_actor_id == records[4].primary_actor_id == third.primary_actor_id
    assert first.primary_actor_id == reader.char_id and first.secondary_actor_ids == [partner.char_id]


@pytest.mark.parametrize("field,value", [
    ("location_id", COAST), ("active_adventure_id", "away"), ("care_adventure_id", "on_call"),
    ("injury_status", "serious"), ("injury_status", "dying"), ("alive", False), ("age", 4),
])
@pytest.mark.parametrize("index", [0, 1])
def test_both_participants_must_be_present_and_available_adults(index, field, value):
    sim, _, _, key = found()
    world = sim.world
    setattr(world.characters[index], field, value)
    assert not practice_dialects(world)
    assert key not in world.characters[0].known_languages
    assert world.characters[1].known_languages[key] == 45


def test_a_common_language_and_a_social_tie_can_carry_the_dialect_away_from_home():
    sim, _, _, key = found()
    world = sim.world
    novice, partner, other = world.characters
    novice.location_id = partner.location_id = other.location_id = COAST
    novice.known_languages = {"sindral": 90}
    novice.add_relation_tag(partner.char_id, "family")
    other.add_relation_tag(partner.char_id, "rival")
    assert not practice_dialects(world)
    novice.known_languages["khazic"] = 35
    practice_dialects(world)
    assert novice.known_languages[key] == 5 and key not in other.known_languages
    other.known_languages[key] = 7
    practice_dialects(world)
    assert other.known_languages[key] == 12


def test_no_same_year_chain_or_roster_order_or_random_selection():
    sim, _, _, key = found()
    world = sim.world
    novice, speaker, visitor = world.characters
    visitor.location_id = ABBEY
    novice.known_languages[key] = 32
    visitor.known_languages = {"sindral": 90}
    novice.known_languages["sindral"] = 45
    rng = sim.rng.getstate()
    other = Simulator.from_dict(sim.to_dict())
    other.world.characters.reverse()
    for game in (sim, other):
        practice_dialects(game.world)
        assert game.rng.getstate() == rng
        assert game.world.get_character_by_id(novice.char_id).known_languages[key] == 37
        assert game.world.get_character_by_id(speaker.char_id).known_languages[key] == 45
        assert key not in game.world.get_character_by_id(visitor.char_id).known_languages
        practice_dialects(game.world)
        assert game.world.get_character_by_id(visitor.char_id).known_languages[key] == 5


def test_the_strongest_partner_wins_stable_ties_and_fluency_is_never_reduced():
    sim, _, _, key = found()
    learner, first, second = sim.world.characters
    second.location_id = ABBEY
    second.known_languages[key] = 100
    learner.known_languages[key] = 88
    result = practice_dialects(sim.world)
    assert result[learner.char_id].partner is second
    assert learner.known_languages[key] == 90 and second.known_languages[key] == 100
    learner.known_languages[key] = 40
    first.known_languages[key] = 100
    result = practice_dialects(sim.world)
    assert result[learner.char_id].partner.char_id == min(first.char_id, second.char_id)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_lore_remembers_the_people_and_place_even_after_they_move(locale):
    sim, _, _, key = found()
    years(sim, 15)
    world = sim.world
    a, b, _ = world.characters
    a.location_id = b.location_id = COAST
    with use_locale(locale):
        ctx = _ctx("")
        show_dialect(world, key, ctx)
        assert tr("chronicle.dialect_learners", fluent=2, learners=0) in ctx.out.text
        for mark in milestones(world)[-2:]:
            text = render_event_record(mark, world=world, strict=True)
            assert a.name in text and b.name in text
            assert text in ctx.out.text and str(mark.year) in ctx.out.text


@pytest.mark.parametrize("field", ["language", "partner_id", "after", "before", "origin", "missing", "self"])
def test_corrupt_conversation_milestones_do_not_survive_load(field):
    sim, _, _, _ = found()
    years(sim, 7)
    saved = sim.to_dict()
    event, = [e for e in saved["world"]["event_records"] if "practice" in e["render_params"]]
    params = event["render_params"]
    if field == "origin":
        event["cause_event_ids"].clear()
    elif field == "missing":
        del params["practice"]
    elif field == "self":
        event["secondary_actor_ids"] = [event["primary_actor_id"]]
        params["practice"]["partner_id"] = event["primary_actor_id"]
    else:
        params["practice"][field] = True if field == "before" else "invalid"
    with pytest.raises(ValueError):
        Simulator.from_dict(saved)
