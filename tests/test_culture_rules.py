"""Opt-in marriage customs use the same recorded ancestry as the family tree."""

import json
import random

import pytest

from fantasy_simulator.character import Character
from fantasy_simulator.character_model.culture import MarriageCustoms
from fantasy_simulator.character_model.kinship import build_kinship_index
from fantasy_simulator.content.setting_bundle import CultureRule, bundle_from_dict_validated
from fantasy_simulator.events.family import resolve_birth_event
from fantasy_simulator.events.relationships import resolve_marriage_event
from fantasy_simulator.events.selection import find_romance_pair
from fantasy_simulator.i18n.engine import use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.kinship_presenter import custom_lines, profile_family_lines
from fantasy_simulator.world import World


@pytest.fixture()
def world():
    world = World()
    bundle = world.setting_bundle
    d = bundle.world_definition
    d.cultures = ["Lake Folk", "Hill Folk"]
    d.culture_rules = [
        CultureRule("lake_folk", (d.site_seeds[0].location_id,), allow_cross_race=False),
        CultureRule("hill_folk", (d.site_seeds[1].location_id,),
                    excluded_relations=("lineal", "siblings", "avuncular", "first_cousins")),
    ]
    world.apply_setting_bundle(bundle)
    return world


def actor(world, key, site=0, race="Human", **kwargs):
    location = world._setting_bundle.world_definition.site_seeds[site].location_id
    person = Character(key, 30, "female", race, "Mage", char_id=key, location_id=location, **kwargs)
    world.add_character(person)
    return person


def test_default_world_keeps_both_payloads_and_the_legacy_draw():
    world = World()
    a, b = actor(world, "a"), actor(world, "b", race="Elf")
    assert "culture_rules" not in world.setting_bundle.world_definition.to_dict()
    assert "culture_key" not in a.to_dict()
    rng = random.Random(9)
    legacy = random.Random(9)
    assert find_romance_pair([a, b], rng, world=world) == find_romance_pair([a, b], legacy)
    assert rng.getstate() == legacy.getstate()


def test_residence_default_explicit_origin_and_round_trip(world):
    lake = actor(world, "a")
    home = actor(world, "b", site=1, residence_location_id=lake.location_id)
    visitor = actor(world, "c", culture_key="hill_folk")
    lake.location_id = home.location_id
    assert lake.culture_key == home.culture_key == "lake_folk"
    assert visitor.culture_key == "hill_folk"
    sim = Simulator(world, seed=10)
    data = json.loads(json.dumps(sim.to_dict()))
    restored = Simulator.from_dict(data)
    assert restored.to_dict() == data
    assert restored.world.get_character_by_id("a").culture_key == "lake_folk"
    rules = world.setting_bundle.world_definition.culture_rules
    assert restored.world.setting_bundle.world_definition.culture_rules == rules
    del data["characters"][0]["culture_key"]
    assert Simulator.from_dict(data).world.get_character_by_id("a").culture_key is None


@pytest.mark.parametrize("site,first,second,expected", [
    (1, "lake_folk", "lake_folk", "lake_folk"),
    (1, "lake_folk", "hill_folk", "hill_folk"),
    (2, "hill_folk", None, "hill_folk"),
    (2, "lake_folk", "hill_folk", None),
])
def test_child_household_or_birthplace_then_seeded_choice(world, site, first, second, expected):
    a = actor(world, "a", site=site, culture_key=first)
    b = actor(world, "b", site=site, culture_key=second)
    sim = Simulator(world, seed=13)
    replay = Simulator.from_dict(sim.to_dict())
    for current in (sim, replay):
        resolve_birth_event(*current.world.characters, current.world, current.rng)
    child = world.characters[-1]
    assert child.culture_key in {a.culture_key, b.culture_key}
    assert child.culture_key == replay.world.characters[-1].culture_key
    assert expected is None or child.culture_key == expected
    assert Simulator.from_dict(sim.to_dict()).world.characters[-1].culture_key == child.culture_key


@pytest.mark.parametrize("relation,first,second", [
    ("lineal", "g", "a"), ("siblings", "p", "q"), ("avuncular", "p", "b"),
    ("first_cousins", "a", "b"),
])
def test_restriction_is_bilateral_uses_dead_relatives_and_blocks_direct_calls(world, relation, first, second):
    people = {key: actor(world, key, site=1) for key in "gpqab"}
    for child, parent in (("p", "g"), ("q", "g"), ("a", "p"), ("b", "q")):
        people[child].add_relation_tag(parent, "parent")
    if first != "g":
        people["g"].alive = False
    a, b = people[first], people[second]
    a.culture_key = "lake_folk"
    rng = random.Random(1)
    state = (a.to_dict(), b.to_dict(), rng.getstate())
    for left, right in [(a, b), (b, a)]:
        assert MarriageCustoms(world).restrictions(left, right) == [("hill_folk", relation)]
        assert find_romance_pair([left, right], rng, world=world) is None
        with pytest.raises(ValueError, match=relation):
            resolve_marriage_event(left, right, world, rng)
    assert state == (a.to_dict(), b.to_dict(), rng.getstate())


def test_dangling_ids_and_friendship_are_not_confirmed_kinship(world):
    a, b = (actor(world, key, site=1) for key in "ab")
    for person in (a, b):
        person.add_relation_tag("missing", "parent")
    a.add_relation_tag(b.char_id, "family")
    assert find_romance_pair([a, b], world=world) == (a, b)


def test_pool_filters_cross_race_without_starving_existing_anniversary(world):
    a, b = actor(world, "a"), actor(world, "b", race="Elf", culture_key="hill_folk")
    c = actor(world, "c")
    assert find_romance_pair([b, a], world=world) is None
    assert find_romance_pair([b, a, c], world=world) == (a, c)
    with pytest.raises(ValueError, match="cross_race"):
        resolve_marriage_event(b, a, world)
    a.spouse_id, b.spouse_id = b.char_id, a.char_id
    assert find_romance_pair([a, b, c], world=world) == (a, b)
    assert resolve_marriage_event(a, b, world).event_type == "anniversary"


@pytest.mark.parametrize("locale,phrase", [("ja", "異なる種族"), ("en", "different races")])
def test_custom_explains_restriction_without_claiming_general_eligibility(world, locale, phrase):
    a, b = actor(world, "a"), actor(world, "b", race="Elf")
    index = build_kinship_index(world)
    with use_locale(locale):
        assert "Lake Folk" in " ".join(profile_family_lines(world, a))
        lines = custom_lines(world, index, "a", "b")
        assert len(lines) == 1 and "Lake Folk" in lines[0] and phrase in lines[0]
        b.race = a.race
        assert not custom_lines(world, index, "a", "b")


@pytest.mark.parametrize("value", [
    None, "lake_folk", [None], [{"culture_key": "missing"}], [{"culture_key": []}],
    [{"culture_key": "lake_folk", "home_site_ids": ["missing"]}],
    [{"culture_key": "lake_folk", "allow_cross_race": 1}],
    [{"culture_key": "lake_folk", "friendly_sparring": 1}],
    [{"culture_key": "lake_folk", "allows_cross_race": False}],
    [{"culture_key": "hill_folk", "excluded_relations": "lineal"}],
    [{"culture_key": "lake_folk", "excluded_relations": ["lineal", "lineal"]}],
    [{"culture_key": "lake_folk", "excluded_relations": ["unknown"]}],
    [{"culture_key": "lake_folk"}, {"culture_key": "lake_folk"}],
])
def test_invalid_bundle_is_rejected(world, value):
    data = world.setting_bundle.to_dict()
    data["world_definition"]["culture_rules"] = value
    with pytest.raises(ValueError, match="culture_rules"):
        bundle_from_dict_validated(data, source="customs")


def test_ambiguous_home_or_stranded_member_rejected_before_replacement(world):
    lake = actor(world, "a")
    previous = world.setting_bundle
    bundle = world.setting_bundle
    d = bundle.world_definition
    d.culture_rules[1] = CultureRule("hill_folk", (lake.location_id,))
    with pytest.raises(ValueError, match="home_site_ids"):
        world.apply_setting_bundle(bundle)
    d.culture_rules = []
    d.cultures.remove("Lake Folk")
    with pytest.raises(ValueError, match="culture_key"):
        world.apply_setting_bundle(bundle)
    assert world.setting_bundle == previous


def test_bad_membership_rejected_on_add_save_and_load(world):
    with pytest.raises(ValueError, match="culture_key"):
        actor(world, "x", culture_key="lost")
    assert not world.characters
    a = actor(world, "a")
    sim = Simulator(world, seed=7)
    payload = sim.to_dict()
    for key in (False, [], "", "lost"):
        payload["characters"][0]["culture_key"] = key
        with pytest.raises(ValueError, match="culture_key"):
            Simulator.from_dict(payload)
    a.culture_key = "lost"
    with pytest.raises(ValueError, match="culture_key"):
        sim.to_dict()
