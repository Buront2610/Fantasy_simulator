"""A historical or unverified spouse is not a current partner."""

import random

import pytest

from fantasy_simulator.character import Character
from fantasy_simulator.character_model.death_resolution import handle_death_side_effects
from fantasy_simulator.character_model.family_tree import build_family_tree, render_family_tree_lines
from fantasy_simulator.events.family import resolve_birth_event
from fantasy_simulator.events.selection import birth_pairs
from fantasy_simulator.i18n import get_locale, set_locale, tr
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.kinship_presenter import profile_family_lines
from fantasy_simulator.world import World


@pytest.fixture
def family():
    world = World()
    for key in ("Ari", "Bea", "Cian"):
        world.add_character(Character(
            key, 28, "Female", "Human", "Warrior", char_id=key, location_id="loc_aethoria_capital",
        ))
    return world


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_death_without_dated_marriage_and_new_union_survive_round_trip(family, locale):
    original = get_locale()
    set_locale(locale)
    try:
        a, b, c = family.characters
        a.spouse_id, b.spouse_id = b.char_id, a.char_id
        assert birth_pairs(family.characters, family) == [(a, b)]
        assert build_family_tree(family).couples[0].active_marriage
        a.alive = False
        handle_death_side_effects(a, family)
        b.spouse_id, c.spouse_id = c.char_id, b.char_id
        sim = Simulator(family, seed=9)
        other = Simulator.from_dict(sim.to_dict())
        a, b, c = other.world.characters
        assert birth_pairs(other.world.characters, other.world) == [(b, c)]
        view = build_family_tree(other.world)
        assert view.married_couple_count == 2
        assert [pair.active_marriage for pair in view.couples] == [False, True]
        assert tr("family_tree_past_marriage") in " ".join(render_family_tree_lines(other.world))
        assert tr("roster_profile_past_spouse", name=b.name) in profile_family_lines(other.world, a)
        assert tr("roster_profile_spouse", name=c.name) in profile_family_lines(other.world, b)
    finally:
        set_locale(original)


@pytest.mark.parametrize("spouse", ["absent", "Bea"])
def test_unverified_link_is_retained_but_not_counted_as_a_current_marriage(family, spouse):
    a, b, c = family.characters
    a.spouse_id = spouse
    b.spouse_id, c.spouse_id = c.char_id, b.char_id
    sim = Simulator(family, seed=8)
    restored = Simulator.from_dict(sim.to_dict())
    assert restored.to_dict() == sim.to_dict()
    assert birth_pairs(family.characters, family) == [(b, c)]
    view = build_family_tree(family)
    assert view.married_couple_count == 1
    assert tr("family_tree_unverified_marriage") in " ".join(render_family_tree_lines(family))
    name = b.name if spouse == b.char_id else tr("kinship.missing_person", id=spouse)
    assert tr("roster_profile_unverified_spouse", name=name) in profile_family_lines(family, a)
    assert tr("roster_profile_spouse", name=name) not in profile_family_lines(family, a)


def test_self_spouse_rejected_before_save_and_after_merging_legacy_fields(family):
    a = family.characters[0]
    data = a.to_dict()
    data["narrative_state"]["spouse_id"] = a.char_id
    with pytest.raises(ValueError, match="spouse_id"):
        Character.from_dict(data)
    # An explicit nested null still supersedes a stale legacy field.
    data["spouse_id"] = a.char_id
    data["narrative_state"]["spouse_id"] = None
    assert Character.from_dict(data).spouse_id is None
    del data["narrative_state"]
    with pytest.raises(ValueError, match="spouse_id"):
        Character.from_dict(data)
    a.spouse_id = a.char_id
    assert birth_pairs(family.characters, family) == []
    with pytest.raises(ValueError, match="spouse_id"):
        a.to_dict()


@pytest.mark.parametrize("duplicate", [False, True])
def test_direct_birth_requires_two_distinct_living_parents_without_rng_draw(family, duplicate):
    a, b, _ = family.characters
    if duplicate:
        b = a
    else:
        b.alive = False
    rng = random.Random(12)
    before = rng.getstate()
    with pytest.raises(ValueError, match="parents"):
        resolve_birth_event(a, b, family, rng)
    assert len(family.characters) == 3 and rng.getstate() == before
