"""Repeated arrivals can establish a name for travellers, with identifiable speakers."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.threads import follow
from fantasy_simulator.language.loan_history import loan_at
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.simulation import Simulator, population
from fantasy_simulator.ui.chronicle_presenter import thread_title
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.arrivals import CONTACT_YEARS, arriving_languages
from fantasy_simulator.world_language.innovations import apply_innovations

KEEP = "loc_stormwatch_keep"
CITY = "loc_aethoria_capital"
TOWN = "loc_silverbrook"


def _game():
    return Simulator(campaign_world(3, seed=4), seed=4)


def _arrive(sim, index, year, site, *, language="sindral"):
    world = sim.world
    actor = world.characters[index]
    actor.location_id, world.year = site, year
    actor.known_languages = {language: 90, "aethic_common": 45}
    world.mark_location_visited(site)
    population._record_speech(sim, actor)
    return world.event_records[-1]


def _loans(world):
    return [c for c in world.language_evolution_history if c.cause_key == "migrant_speech"]


def test_two_independent_waves_are_remembered_even_when_the_speakers_are_gone():
    sim = _game()
    world = sim.world
    early = _arrive(sim, 0, 1000, KEEP)
    assert not _loans(world)
    second = _arrive(sim, 1, 1000 + CONTACT_YEARS, CITY)
    loan, = _loans(world)
    assert loan.payload["root_key"] == "traveller"
    assert loan.cause_event_id == second.record_id
    assert second.render_params["arrival_speech"]["earlier"] == early.record_id
    assert not apply_innovations(world, second, "khazic")
    grammar = world.language_engine.grammar_at(world.language_evolution_history)
    transfer = loan_at(grammar, 1)
    assert transfer.previous.surface in early.tablets[0].surface
    assert transfer.previous.surface in second.tablets[0].surface
    other = _arrive(sim, 2, world.year + 1, CITY)
    assert loan.payload["form"] in other.tablets[0].surface and len(_loans(world)) == 1
    for actor in world.characters:
        actor.known_languages = {}
    archive = Archive.current(world)
    key = Key(second.record_id, CITY)
    archive.published[key] = second
    link, = [t for t in follow(archive, key) if t.event == early]
    assert link.reason == "arrival"
    assert "1000" in thread_title(world, link) and early.render_params["name"] not in thread_title(world, link)
    compact_world_history(world, max_event_records=1, recent_years=0)
    assert world.get_event_by_id(early.record_id)
    assert Simulator.from_dict(deepcopy(sim.to_dict())).to_dict() == sim.to_dict()


@pytest.mark.parametrize("index, year, site, language", [
    (0, 1001, KEEP, "sindral"), (1, 1000, KEEP, "sindral"), (1, 1001, KEEP, "khazic"),
    (1, 1001, TOWN, "sindral"), (1, 1001 + CONTACT_YEARS, CITY, "sindral"),
])
def test_repetition_requires_distinct_waves_speakers_and_a_shared_host_community(index, year, site, language):
    sim = _game()
    _arrive(sim, 0, 1000, KEEP)
    _arrive(sim, index, year, site, language=language)
    assert not _loans(sim.world)


def test_a_replaced_word_cannot_be_established_by_an_earlier_wave():
    sim = _game()
    original = _arrive(sim, 0, 1000, KEEP)
    form = original.render_params["arrival_speech"]["form"]
    sim.world.language_evolution_history.append(Change(
        1000, "sindral", kind="lexical", payload={"root_key": "traveller", "form": form},
    ))
    _arrive(sim, 1, 1001, CITY)
    assert not _loans(sim.world)


def test_migrant_receives_earlier_language_and_keeps_manually_authored_skills(monkeypatch):
    sim = _game()
    world = sim.world
    people = world.characters[:2]
    actor = people[0]
    actor.race, actor.location_id, actor.known_languages = "Orc", KEEP, {}
    arriving_languages(world, actor)
    assert actor.known_languages == {"orcish_steppe": 90, "aethic_common": 45}
    actor.known_languages = {"khazic": 77}
    arriving_languages(world, actor)
    assert actor.known_languages == {"khazic": 77}
    people[1].location_id = TOWN
    people[1].known_languages = {"quenic": 80}
    monkeypatch.setattr(population, "add_migrant_adventurers", lambda *a, **kw: people)
    population.run_population_maintenance(sim)
    group, = world.get_events_by_kind("immigration")
    assert group.render_params["count"] == 2 and not group.tablets
    events = world.get_events_by_kind("migrant_speech")
    assert len(events) == 2
    for e, migrant in zip(events, people, strict=True):
        assert e.primary_actor_id == migrant.char_id
        assert e.location_id == migrant.location_id == e.tablets[0].site_id


def test_mismatched_speaker_or_destination_invalidates_the_saved_contact():
    sim = _game()
    _arrive(sim, 0, 1000, KEEP)
    event = _arrive(sim, 1, 1050, CITY)
    state = sim.to_dict()
    for key, bad in (("earlier", event.record_id), ("recipient", "khazic"), ("form", "wrong"), ("entry", True)):
        forged = deepcopy(state)
        forged["world"]["event_records"][-1]["render_params"]["arrival_speech"][key] = bad
        with pytest.raises(ValueError):
            Simulator.from_dict(forged)


def test_a_campaign_without_the_arrival_rule_keeps_its_original_population_log(monkeypatch):
    sim = _game()
    world = sim.world
    bundle = world.setting_bundle
    rules = bundle.world_definition.language_innovations
    rules[:] = [rule for rule in rules if rule.trigger != "migrant_speech"]
    world.apply_setting_bundle(bundle)
    monkeypatch.setattr(population, "add_migrant_adventurers", lambda *a, **kw: world.characters[:2])
    population.run_population_maintenance(sim)
    event, = world.get_events_by_kind("immigration")
    assert event.render_params["count"] == 2 and not event.tablets
    assert not world.get_events_by_kind("migrant_speech")
