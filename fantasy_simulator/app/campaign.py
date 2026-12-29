"""Aethoria settings and starting residents shared by new campaigns and the play audits."""

from __future__ import annotations

import random
from typing import Any

from ..character_creator import CharacterCreator
from ..content.aethoria_customs import campaign_customs, campaign_innovations, campaign_vocabulary
from ..world import World

REFERENCE_LIFESPAN = 80


def campaign_world(
    num_characters: int = 0, seed: int | None = None, *, reference: int | None = REFERENCE_LIFESPAN,
) -> World:
    """Opt in at creation. Imported bundles and saved worlds keep their own clocks."""
    world = World()
    if reference is not None:
        bundle = world.setting_bundle
        bundle.world_definition.lifecycle_reference_lifespan_years = reference
        bundle.world_definition.culture_rules = campaign_customs()
        bundle.world_definition.regional_annals = True
        bundle.world_definition.semantic_roots.extend(campaign_vocabulary())
        bundle.world_definition.language_innovations.extend(campaign_innovations())
        world.apply_setting_bundle(bundle)
    if not num_characters:
        return world

    creator = CharacterCreator(world.setting_bundle)
    location_ids = [loc.id for loc in world.grid.values() if loc.region_type != "dungeon"]
    rng: Any = random.Random(seed) if seed is not None else random
    for _ in range(num_characters):
        actor = creator.create_random(rng=rng)
        actor.location_id = rng.choice(location_ids)
        world.add_character(actor, rng=rng)
    return world
