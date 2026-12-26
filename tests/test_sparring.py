"""Friendly automatic encounters keep combat rolls, names and evidence, without a battle injury."""

import random
from dataclasses import replace

import pytest

from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.character import Character
from fantasy_simulator.character_model.culture import prefer_sparring
from fantasy_simulator.combat_system.log_index import build_combat_log_index
from fantasy_simulator.events import EventSystem
from fantasy_simulator.events.selection import _pair_event
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_event.rendering import render_event_record


@pytest.fixture
def pair():
    world = campaign_world()
    for key, site in [("a", "loc_stormwatch_keep"), ("b", "loc_frostpeak_summit")]:
        world.add_character(Character(key, 35, "female", "Human", "Mage", char_id=key, location_id=site))
    a, b = world.characters
    assert a.culture_key != b.culture_key
    b.location_id = a.location_id
    return world, a, b


def encounter(world, a, b):
    return _pair_event(EventSystem(), "battle", [a, b], world, random.Random(21))


@pytest.mark.parametrize("tie", ["spouse", "parent", "sibling", "trusted"])
def test_friendly_bouts_are_replayable_and_do_not_create_injuries_or_rivals(pair, tie):
    world, a, b = pair
    if tie == "spouse":
        a.spouse_id, b.spouse_id = b.char_id, a.char_id
    elif tie == "parent":
        a.add_relation_tag("b", "child")
    elif tie == "sibling":
        parent = Character("p", 70, "male", "Human", "Mage", char_id="p", location_id=a.location_id)
        world.add_character(parent)
        parent.alive = False
        for actor in (a, b):
            actor.add_relation_tag("p", "parent")
    else:
        a.update_mutual_relationship(b, 50)
    sim = Simulator(world, seed=12)
    before = sim.to_dict()
    scores = (a.get_relationship("b"), b.get_relationship("a"))
    assert prefer_sparring(world, a, b) and prefer_sparring(world, b, a)
    with use_locale("ja"):
        result = encounter(world, a, b)
        assert result.event_type == "sparring"
        record = sim._record_event(result, a.location_id)
    assert not result.stat_changes
    assert a.injury_status == b.injury_status == "none"
    assert not a.has_relation_tag("b", "rival") and not b.has_relation_tag("a", "rival")
    assert (a.get_relationship("b"), b.get_relationship("a")) == (scores[0] + 2, scores[1] + 2)
    assert a.history[-1] == b.history[-1]
    restored = Simulator.from_dict(sim.to_dict())
    assert restored.to_dict() == sim.to_dict()
    one, = build_combat_log_index(restored.world, character_id="b")
    assert one.source_kind == "sparring" and one.round_count >= 1
    assert one.source_id == record.record_id
    with use_locale("en"):
        saved = restored.world.get_event_by_id(record.record_id)
        assert render_event_record(saved, world=restored.world) == tr("events.sparring.summary", **saved.render_params)
    with use_locale("ja"):
        other = Simulator.from_dict(before)
        again = encounter(other.world, *other.world.characters[:2])
        assert again == result


@pytest.mark.parametrize("barrier", ["rival", "resentment", "unconfirmed", "stranger", "one_sided", "custom"])
def test_hostility_or_unconfirmed_bonds_do_not_get_the_friendly_outcome(pair, barrier):
    world, a, b = pair
    if barrier in ("rival", "resentment", "custom"):
        a.spouse_id, b.spouse_id = b.char_id, a.char_id
    if barrier == "rival":
        a.update_mutual_relationship(b, 95)
        b.add_relation_tag("a", "rival")
    elif barrier == "resentment":
        a.update_mutual_relationship(b, 80, delta_other=-1)
    elif barrier == "unconfirmed":
        for actor in (a, b):
            actor.add_relation_tag("unknown", "parent")
        a.spouse_id = b.char_id
    elif barrier == "one_sided":
        a.update_mutual_relationship(b, 100, delta_other=49)
    elif barrier == "custom":
        bundle = world.setting_bundle
        definition = bundle.world_definition
        definition.culture_rules = [replace(rule, friendly_sparring=False) if rule.culture_key == a.culture_key
                                    else rule for rule in definition.culture_rules]
        world.apply_setting_bundle(bundle)
        old = next(rule for rule in definition.culture_rules if rule.culture_key == a.culture_key)
        assert "friendly_sparring" not in old.to_dict()
    assert not prefer_sparring(world, a, b) and not prefer_sparring(world, b, a)
    assert encounter(world, a, b).event_type == "battle"


def test_explicit_battles_remain_hostile(pair):
    world, a, b = pair
    a.update_mutual_relationship(b, 60)
    result = EventSystem().event_battle(a, b, world, rng=random.Random(21))
    assert result.event_type == "battle"
    assert a.get_relationship("b") < 60
