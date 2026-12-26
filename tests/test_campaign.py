"""New campaigns explicitly choose a clock. Existing saves and custom bundles retain theirs."""

import random
from unittest.mock import patch

import pytest

from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.app.exploration import exploration_leaders
from fantasy_simulator.character_model.culture import local_culture
from fantasy_simulator.character_model.life_stages import life_stages
from fantasy_simulator.events.selection import find_romance_pair
from fantasy_simulator.i18n import tr
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_setup import screen_custom_simulation, screen_new_simulation
from fantasy_simulator.ui.ui_context import UIContext
from fantasy_simulator.world import World
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend


@pytest.mark.parametrize("custom", [True, False])
def test_new_game_uses_species_clock_for_initial_characters_and_starts_on_day_one(custom):
    inp = (ScriptedInputBackend(answers=["mage", "A", "0"], menu_keys=["create_template", "start_simulation"])
           if custom else ScriptedInputBackend(answers=["12", "0", "7"]))
    out = RecordingRenderBackend()
    with patch("fantasy_simulator.ui.screen_setup._show_results") as show:
        (screen_custom_simulation if custom else screen_new_simulation)(UIContext(inp=inp, out=out))
    sim = show.call_args.args[0]
    assert tr("simulation.growth") in out.text
    assert tr("simulation_complete") not in out.text
    assert sim.elapsed_days == 0
    first = sim.world.characters[0]
    assert first.race == "Elf"
    assert first.culture_key
    assert first.culture_key == local_culture(
        sim.world.setting_bundle.world_definition, first.residence_location_id or first.location_id,
    )
    if custom:
        assert first.name == "A"
    stages = life_stages(first, sim.world)
    lo, hi = stages.age_range(20, 40) if custom else stages.age_range(16, 55)
    assert 55 < lo <= first.age <= hi
    assert stages.reference == 80
    assert first in exploration_leaders(sim)
    loaded = Simulator.from_dict(sim.to_dict())
    assert loaded.to_dict() == sim.to_dict()
    for age in [1, 18, first.age]:
        actor = loaded.world.characters[0]
        actor.age = age
        assert (actor in exploration_leaders(loaded)) == stages.mature(age)


def test_new_campaign_settings_do_not_leak_into_saved_or_unconfigured_worlds():
    old = Simulator(campaign_world(12, 7, reference=None), seed=1007)
    data = old.to_dict()
    campaign_world(12, 7)
    restored = Simulator.from_dict(data)
    assert restored.to_dict() == data
    assert not life_stages(restored.world.characters[0], restored.world).enabled
    assert World().setting_bundle.world_definition.lifecycle_reference_lifespan_years is None
    assert not restored.world.setting_bundle.world_definition.culture_rules
    assert all(actor.culture_key is None for actor in restored.world.characters)


def test_campaign_hometowns_and_marriage_customs_survive_a_move_and_a_parents_death():
    world = campaign_world(3, 7)
    definition = world.setting_bundle.world_definition
    sites = [key for rule in definition.culture_rules for key in rule.home_site_ids]
    assert len(sites) == len(set(sites)) == len(world.grid)
    assert set(sites) == {site.id for site in world.grid.values()}
    assert {rule.culture_key for rule in definition.culture_rules} == {c.key for c in definition.culture_entries()}
    assert all(rule.allow_cross_race for rule in definition.culture_rules)
    parent, a, b = world.characters
    original = b.culture_key
    b.location_id = a.location_id
    a.update_relationship(b.char_id, 100)
    b.update_relationship(a.char_id, 100)
    rng = random.Random(2)
    assert find_romance_pair([a, b], rng, world=world)
    for sibling in (a, b):
        sibling.add_relation_tag(parent.char_id, "parent")
    parent.alive = False
    sim = Simulator(world, seed=1007)
    loaded = Simulator.from_dict(sim.to_dict()).world
    _, a, b = loaded.characters
    assert b.culture_key == original
    assert find_romance_pair([a, b], rng, world=loaded) is None
