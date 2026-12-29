"""Validation entry point for setting bundles."""

from __future__ import annotations

from ..character_model.life_stages import validate_life_stages
from ..language.innovation_rules import validate_innovations
from .cultures import validate_culture_rules
from .setting_bundle_schema import SettingBundle
from .setting_bundle_validation_language import (
    validate_language_families,
    validate_language_communities,
    validate_languages,
    validate_site_language_references,
)
from .setting_bundle_validation_world import (
    validate_bundle_identity,
    validate_bundle_unique_names,
    validate_faction_relationships,
    validate_naming_rules,
    validate_route_seeds,
    validate_rule_overrides,
    validate_site_seeds,
)


def validate_setting_bundle(bundle: SettingBundle, *, source: str) -> None:
    world = bundle.world_definition
    validate_bundle_identity(bundle, world, source=source)
    validate_bundle_unique_names(world, source=source)
    validate_life_stages(world, source=source)
    days = world.route_days_per_cost
    if days is not None and (type(days) is not int or days < 1):
        raise ValueError(f"{source}: route_days_per_cost must be a positive integer")
    site_ids, canonical_ids = validate_site_seeds(world, source=source)
    validate_culture_rules(world, canonical_ids)
    if type(world.regional_annals) is not bool:
        raise ValueError(f"{source}: regional_annals must be a boolean")
    validate_route_seeds(world, canonical_ids, source=source)
    validate_faction_relationships(world, canonical_ids, source=source)
    validate_naming_rules(world, source=source)
    language_index = validate_languages(world, source=source)
    validate_innovations(world)
    validate_language_families(world, language_index, site_ids, source=source)
    validate_language_communities(world, language_index, site_ids, source=source)
    validate_site_language_references(world, language_index, source=source)
    validate_rule_overrides(world, source=source)
