"""A linguistic frontier can run through the middle of one language area."""

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.app.teaching import teach, teaching_options
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.fieldwork import prepare
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.chronicles.word_routes import Usage
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.language.loan_history import loan_at
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_presenter import show_page
from fantasy_simulator.ui.screen_lore import screen_world_lore
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx
from tests.test_language_arrivals import CITY, KEEP, TOWN, _arrive, _game
from tests.test_language_innovations import reopen
from tests.test_market_annals import game, journey

EAST = "loc_hearthglow_town"
COMMON = "aethic_common"


def crossing():
    sim = game()
    opening = reopen(sim.world, "route_014")
    first = journey(sim, sim.world.characters[0], CITY)
    return sim, opening, first


def test_a_new_name_for_salt_follows_an_actual_chain_of_speakers_after_each_towns_local_receipt():
    sim, opening, first = crossing()
    world = sim.world
    merchant = world.characters[0]
    second = journey(sim, merchant, EAST)
    third = journey(sim, merchant, CITY)
    for stop, witness in ((first, opening), (second, first)):
        assert stop.render_params["word_passage"]["words"] == {opening.record_id: witness.record_id}
        assert witness.record_id in stop.cause_event_ids
        sent, received = stop.tablets
        assert sent.stage_id == received.stage_id and sent.language_key == received.language_key == COMMON
        assert "funot" in sent.surface and "fugew" in received.surface
        assert not sent.retained and dict(received.retained) == {"salt": received.cursor - 1}
        assert "retained" not in sent.to_dict()
        assert read_text(scribal_grammar(world), received, stop.year).surface == received.surface
    assert "word_passage" not in third.render_params
    assert all("funot" in t.surface for t in third.tablets)
    assert len(Usage.current(world).sites[first.tablets[0].cursor]) == 3
    world.advance_time(150)
    compact_world_history(world, max_event_records=1, recent_years=0)
    data = sim.to_dict()
    restored = Simulator.from_dict(data)
    assert restored.to_dict() == data
    assert restored.world.get_event_by_id(first.record_id).tablets == first.tablets


@pytest.mark.parametrize("fluency,target", [(34, CITY), (100, "loc_skyveil_monastery")])
def test_no_automatic_borrowing_by_a_stranger_or_into_a_different_language(fluency, target):
    sim = game()
    actor = sim.world.characters[0]
    actor.known_languages = {COMMON: fluency}
    reopen(sim.world, "route_014")
    outbound = journey(sim, actor, target)
    assert "word_passage" not in outbound.render_params
    inbound = journey(sim, actor, TOWN)
    assert "word_passage" not in inbound.render_params
    if target == CITY:
        assert "fugew" in inbound.tablets[0].surface
        assert "funot" in inbound.tablets[1].surface


def test_preserving_a_stem_does_not_stop_sound_change_or_poison_the_shared_dictionary():
    sim = game()
    world = sim.world
    reopen(world, "route_014")
    change = Change(world.year, COMMON, "w", "s")
    assert world._apply_language_evolution_record(change)
    world.language_evolution_history.append(change)
    event = journey(sim, world.characters[0], CITY)
    tablet = event.tablets[1]
    grammar = scribal_grammar(world)
    assert grammar.lexeme(COMMON, "salt").surface == "not"
    local = grammar.retaining(tablet.retained)
    assert local.lexeme(COMMON, "salt").surface == "ges"
    assert "fuges" in tablet.surface and "funot" in read_text(grammar, tablet, event.year, modern=True).surface
    assert grammar.lexeme(COMMON, "salt").surface == "not"
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


def test_a_nonmerchant_carries_a_migrant_name_and_only_subsequent_records_in_that_town_use_it():
    sim = _game()
    world = sim.world
    _arrive(sim, 0, 1000, KEEP)
    contact = _arrive(sim, 1, 1001, CITY)
    first = _arrive(sim, 2, 1002, TOWN)
    carrier = world.characters[1]
    carrier.job = "Warrior"
    handoff = journey(sim, carrier, TOWN)
    assert not handoff.tablets and handoff.render_params["word_passage"]["words"] == {
        contact.record_id: contact.record_id,
    }
    later = _arrive(sim, 2, 1002, TOWN)
    old, new = first.tablets[0], later.tablets[0]
    assert old.stage_id == new.stage_id and old.retained == (("traveller", 0),)
    assert not new.retained and new.surface != old.surface
    world.advance_time(120)
    compact_world_history(world, max_event_records=1, recent_years=0)
    stored = Simulator.from_dict(sim.to_dict()).world
    assert stored.get_event_by_id(handoff.record_id)
    assert stored.get_event_by_id(later.record_id).tablets[0] == new


def study_receipt():
    sim, opening, event = crossing()
    world = sim.world
    world.year += 300
    reader = world.characters[1]
    reader.location_id = CITY
    reader.known_languages = {"orcish_steppe": 90}
    key = Key(event.record_id, CITY)
    excavate(sim, next(plan for plan in excavation_options(sim, reader.char_id) if plan.key == key))
    for _ in range(10):
        reading = preview(sim, key, reader.char_id)
        note = study(sim, key, reader.char_id, reading.infer_role()).render_params["chronicle"]
        if note["published"]:
            assert note["words"]["salt"] == "gew"
            return sim, key
    raise AssertionError("The provincial account could not be published")


def test_the_same_reader_can_consult_people_who_still_say_the_older_word():
    sim = game()
    world = sim.world
    merchant, reader = world.characters
    merchant.known_languages = {COMMON: 30}
    reopen(world, "route_014")
    event = journey(sim, merchant, CITY)
    world.year += 300
    reader.location_id = CITY
    reader.known_languages = {COMMON: 90}
    key = Key(event.record_id, CITY)
    excavate(sim, next(plan for plan in excavation_options(sim, reader.char_id) if plan.key == key))
    reader.location_id = TOWN
    away, _, _ = prepare(world, Archive.current(world), key, reader)
    assert away.method == "trace" and away.unknown == ("salt",)
    reader.location_id = CITY
    local = preview(sim, key, reader.char_id)
    assert local.method == "fluent" and local.clues["salt"].modern == "gew"
    publication = study(sim, key, reader.char_id)
    assert publication.render_params["chronicle"]["published"]
    # A later visitor cannot change the basis for a completed translation.
    merchant.location_id = TOWN
    merchant.known_languages[COMMON] = 90
    assert "word_passage" in journey(sim, merchant, CITY).render_params
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_lore_and_archive_display_the_places_and_the_actual_carrier(locale):
    sim, key = study_receipt()
    world = sim.world
    event = world.get_event_by_id(key.source_id)
    with use_locale(locale):
        ctx = _ctx("")
        screen_world_lore(ctx, world=world)
        assert "gew" in ctx.out.text and "not" in ctx.out.text
        assert world.location_name(CITY) in ctx.out.text
        assert tr("chronicle.word_delivered") in render_event_record(event, locale=locale, world=world, strict=True)
        ctx = _ctx("")
        show_page(world, Archive.current(world), key, ctx)
        assert tr("chronicle.heard", year=1000, name=event.render_params["name"], origin=world.location_name(TOWN),
                  target=world.location_name(CITY)) in ctx.out.text
        assert "gew" in ctx.out.text and "funot" in ctx.out.text


def test_a_translator_can_revive_the_provincial_word_instead_of_teaching_the_loan_back_to_itself():
    sim, key = study_receipt()
    plan = next(option for option in teaching_options(sim, source=key) if option.lesson.root == "salt")
    assert plan.lesson.original == plan.lesson.form == "gew" and plan.lesson.previous == "not"
    teach(sim, plan)
    grammar = scribal_grammar(sim.world)
    transfer = loan_at(grammar, len(grammar.history.history))
    assert transfer.source.surface == grammar.lexeme(COMMON, "salt").surface == "gew"
    assert transfer.previous.surface == "not"
    data = sim.to_dict()
    assert Simulator.from_dict(data).to_dict() == data
    del data["world"]["language_evolution_history"][-1]["payload"]["source_limit"]
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


@pytest.mark.parametrize("damage", ["forged", "missing", "origin", "younger", "speech", "road", "date",
                                    "root", "boolean", "language", "future", "unknown"])
def test_passage_evidence_and_older_vocabulary_are_checked_even_without_access_to_the_carrier(damage):
    sim, opening, first = crossing()
    journey(sim, sim.world.characters[0], EAST)
    data = sim.to_dict()
    a, b = data["world"]["event_records"][-2:]
    report = b["render_params"]["word_passage"]
    if damage == "forged":
        report["words"][opening.record_id] = b["record_id"]
    elif damage == "missing":
        del a["render_params"]["word_passage"]
    elif damage == "origin":
        report["words"][opening.record_id] = opening.record_id
    elif damage == "younger":
        b["cause_event_ids"].remove(first.record_id)
    elif damage == "speech":
        report["fluency"] = 34
    elif damage == "road":
        report["route"] = "route_014"
    elif damage == "date":
        report["cursor"] = 0
    elif damage == "language":
        report["language"] = "khazic"
    elif damage == "future":
        a["tablets"][1]["retained"]["salt"] = 8
    elif damage == "unknown":
        del a["tablets"][1]["retained"]
    else:
        a["tablets"][1]["retained"] = {"salt": True} if damage == "boolean" else {"merchant": 0}
    with pytest.raises(ValueError):
        Simulator.from_dict(data)
