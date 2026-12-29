"""A dialect emerges from dated people and roads. Its grammar is inherited, then local."""

import pytest

from fantasy_simulator.character_model.life_stages import life_stages
from fantasy_simulator.events.childhood import advance_childhood
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_lore import screen_world_lore
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.arrivals import arriving_languages
from fantasy_simulator.world_language.regional import DIALECT, local_language
from tests.test_adventure_decisions import _ctx
from tests.test_language_arrivals import _arrive, _game

ABBEY = "loc_skyveil_monastery"
COAST = "loc_coral_cove"
SUMMIT = "loc_frostpeak_summit"


def found():
    sim = _game()
    first = _arrive(sim, 0, 1000, ABBEY, language="khazic")
    second = _arrive(sim, 1, 1050, ABBEY, language="khazic")
    return sim, first, second, local_language(sim.world, ABBEY)


def test_two_generations_leave_a_dated_branch_and_a_local_loan_without_rewriting_the_source():
    sim, first, second, key = found()
    world = sim.world
    before = second.tablets[0]
    history = world.language_evolution_history
    split, shift, loan = history
    assert first.record_id in second.cause_event_ids
    assert split.kind == "split" and split.cause_key == DIALECT and split.language_key == key
    assert shift.kind == "syntax" and loan.kind == "borrowing"
    assert {c.cause_event_id for c in history} == {second.record_id}
    assert world.characters[1].known_languages[key] == 45
    assert key not in world.characters[2].known_languages
    third = _arrive(sim, 2, 1050, ABBEY, language="khazic")
    after = third.tablets[0]
    assert before.language_key == first.tablets[0].language_key == local_language(world, COAST) == "quenic"
    assert after.language_key == key != before.language_key
    assert "ne ‹dum›" in before.surface and "dom ‹dum›" in after.surface
    grammar = world.language_engine.grammar_at(history)
    assert grammar.lexeme("quenic", "traveller").surface == "ne"
    assert grammar.syntax("quenic").clause_order == "VOS"
    assert grammar.syntax(key).clause_order == "VSO"
    assert grammar.syntax(key).adposition == grammar.syntax("quenic").adposition == "post"
    assert before.surface.index("Lumenor") < before.surface.index("‹dum›")
    assert after.surface.index("Lumenor") > after.surface.index("‹dum›")
    world.advance_time(125)
    assert any(c.kind == "sound" and c.language_key == key for c in world.language_evolution_history)
    compact_world_history(world, max_event_records=1, recent_years=0)
    saved = sim.to_dict()
    restored = Simulator.from_dict(saved)
    assert restored.to_dict() == saved
    assert restored.world.get_event_by_id(second.record_id).tablets[0] == before
    assert restored.world.get_event_by_id(third.record_id).tablets[0] == after


@pytest.mark.parametrize("index,year,place,donor", [
    (0, 1050, ABBEY, "khazic"), (1, 1049, ABBEY, "khazic"), (1, 1151, ABBEY, "khazic"),
    (1, 1050, COAST, "khazic"), (1, 1050, ABBEY, "sindral"), (1, 1050, ABBEY, "quenic"),
])
def test_different_people_speaking_the_same_foreign_language_must_reach_the_same_site(index, year, place, donor):
    sim = _game()
    _arrive(sim, 0, 1000, ABBEY, language="khazic")
    _arrive(sim, index, year, place, language=donor)
    assert local_language(sim.world, ABBEY) == local_language(sim.world, COAST) == "quenic"


@pytest.mark.parametrize("situation", ["open", "closed", "interrupted", "brief", "legacy"])
def test_a_direct_road_to_the_parent_community_must_be_continuously_closed(situation):
    sim = _game()
    world = sim.world
    if situation == "legacy":
        bundle = world.setting_bundle
        bundle.world_definition.regional_annals = False
        world.apply_setting_bundle(bundle)
    first = _arrive(sim, 0, 1000, SUMMIT)
    if situation != "open":
        world.year += int(situation == "brief")
        assert world.apply_route_blocked_change("route_001", True)
    if situation == "interrupted":
        world.year = 1025
        assert world.apply_route_blocked_change("route_001", False)
        assert world.apply_route_blocked_change("route_001", True)
    event = _arrive(sim, 1, 1050, SUMMIT)
    key = local_language(world, SUMMIT)
    if situation == "closed":
        assert key != "khazic"
        closure, = event.render_params["arrival_speech"]["dialect"]["barriers"]
        assert {closure, first.record_id} <= set(event.cause_event_ids)
        assert world.apply_route_blocked_change("route_001", False)
    else:
        assert key == "khazic"
    saved = sim.to_dict()
    assert local_language(Simulator.from_dict(saved).world, SUMMIT) == key


def test_a_child_learns_only_during_years_with_a_present_adult_speaker_and_migrants_keep_their_mother_tongue():
    sim, _, _, key = found()
    world = sim.world
    _, adult, child = world.characters
    child.location_id = ABBEY
    child.race = "Human"
    child.known_languages.clear()
    stages = life_stages(child, world)
    for age in range(1, 6):
        child.age = age
        advance_childhood(child, world, stages)
    progress = child.known_languages[key]
    assert 0 < progress < 90
    adult.location_id = COAST
    for age in range(6, 11):
        child.age = age
        advance_childhood(child, world, stages)
    assert child.known_languages[key] == progress
    adult.location_id = ABBEY
    for age in range(11, 26):
        child.age = age
        advance_childhood(child, world, stages)
    assert progress < child.known_languages[key] < 90
    child.known_languages.clear()
    arriving_languages(world, child)
    assert child.known_languages[key] == 45 and child.known_languages["aethic_common"] == 90


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_lore_explains_the_real_waves_and_counts_living_speakers(locale):
    sim, first, second, key = found()
    name = second.render_params["arrival_speech"]["dialect"]["name"]
    with use_locale(locale):
        ctx = _ctx("")
        screen_world_lore(ctx, world=sim.world)
        assert first.render_params["name"] in ctx.out.text and second.render_params["name"] in ctx.out.text
        assert tr("chronicle.dialect_order", before="VOS", after="VSO") in ctx.out.text
        assert tr("chronicle.dialect_border") in ctx.out.text and name in ctx.out.text
        assert tr("chronicle.dialect_news", dialect=name) in render_event_record(second, world=sim.world, strict=True)
        site = sim.world.location_name(ABBEY)
        assert tr("chronicle.dialect_speakers", count=1, local=1, site=site) in ctx.out.text


def test_failure_to_write_the_foundation_cannot_leave_a_phantom_dialect(monkeypatch):
    sim = _game()
    _arrive(sim, 0, 1000, ABBEY, language="khazic")
    monkeypatch.setattr("fantasy_simulator.chronicles.writing._inscribe", lambda *_: None)
    event = _arrive(sim, 1, 1050, ABBEY, language="khazic")
    assert not event.tablets and not event.cause_event_ids
    assert "dialect" not in event.render_params["arrival_speech"]
    assert local_language(Simulator.from_dict(sim.to_dict()).world, ABBEY) == "quenic"


@pytest.mark.parametrize("fake", ["date", "source", "contact", "grammar", "missing", "earlier", "key", "barrier",
                                  "interval"])
def test_load_checks_the_people_place_date_and_the_grammatical_change(fake):
    sim, first, second, key = found()
    saved = sim.to_dict()
    history = saved["world"]["language_evolution_history"]
    receipt = saved["world"]["event_records"][-1]
    if fake == "date":
        saved["world"]["event_records"][-2]["year"] += 1
    elif fake == "source":
        history[0]["cause_event_id"] = first.record_id
    elif fake == "contact":
        receipt["cause_event_ids"].remove(first.record_id)
    elif fake == "grammar":
        history[1]["payload"]["value"] = "SVO"
    elif fake == "missing":
        history.pop(1)
    elif fake == "earlier":
        receipt["render_params"]["arrival_speech"]["earlier"] = second.record_id
    elif fake == "key":
        receipt["render_params"]["arrival_speech"]["dialect"]["key"] = "quenic"
    elif fake == "interval":
        history[0]["payload"]["evolution_interval_years"] = "999999"
    else:
        receipt["render_params"]["arrival_speech"]["dialect"]["barriers"].append(first.record_id)
    with pytest.raises(ValueError):
        Simulator.from_dict(saved)
