"""A load must not turn a structural map rebuild into a historical rename."""

from __future__ import annotations

import json

import pytest

from fantasy_simulator.content.setting_bundle import (
    LanguageDefinition, NamingRulesDefinition, SettingBundle, SiteSeedDefinition, WorldDefinition,
)
from fantasy_simulator.language.schema import SoundChangeRuleDefinition
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord


def _world_with_attested_rename() -> World:
    # Force an attested sound change rather than assuming the first year of a
    # random world will affect a place name under every phonology algorithm.
    world = World(year=1000)
    world.setting_bundle = SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="test", display_name="Test", lore_text="A valley.",
            site_seeds=[SiteSeedDefinition(
                location_id="loc_valley", name="Valley", description="A settlement.",
                region_type="city", x=0, y=0, language_key="valley",
            )],
            languages=[LanguageDefinition(
                language_key="valley", display_name="Valley",
                seed_syllables=["tor"], lexicon_size=1, toponym_suffixes=["um"], toponym_patterns=["RY"],
                evolution_rule_pool=[SoundChangeRuleDefinition(rule_key="valley.e_a", source="e", target="a")],
            )],
            naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
        ),
    )
    old_name = world.location_endonym("loc_valley")
    source = world.record_event(WorldEventRecord(
        record_id="evt_contact", kind="route_opened", year=world.year, location_id="loc_valley",
    ))
    assert world.apply_language_evolution_from_event(source, cause_key="route_opened") is not None
    change = world.location_name_records("loc_valley")[-1]
    assert change.source_event_id == source.record_id
    assert change.previous_surface == old_name and change.surface != old_name
    world.advance_time(1)
    return world


def test_evolved_location_history_and_language_cache_roundtrip_without_new_records(tmp_path) -> None:
    sim = Simulator(_world_with_attested_rename(), seed=1017)
    initial = sim.world.to_dict()
    before, after = (tmp_path / name for name in ("initial.json", "loaded.json"))
    assert save_simulation(sim, str(before))

    for _ in range(2):
        loaded = load_simulation(str(before))
        assert loaded is not None
        assert loaded.world.location_name_history == sim.world.location_name_history
        assert loaded.world.language_status() == sim.world.language_status()
        assert save_simulation(loaded, str(after))
        result = json.loads(after.read_text(encoding="utf-8"))["world"]
        for key in ("location_name_history", "language_evolution_history", "language_runtime_states", "grid"):
            assert result[key] == initial[key]
        before, after = after, before


def test_missing_surface_uses_last_observed_endonym_without_adding_history() -> None:
    world = World()
    payload = world.to_dict()
    entry = next(item for item in payload["grid"] if item["id"] == "loc_the_grey_pass")
    entry.pop("generated_endonym")
    history = payload["location_name_history"]
    previous = next(item for item in history if item["location_id"] == "loc_the_grey_pass")
    history.append({**previous, "surface": "Earlier Spelling", "year": world.year + 1})

    restored = World.from_dict(payload)
    assert restored.get_location_by_id("loc_the_grey_pass").generated_endonym == "Earlier Spelling"
    assert restored.to_dict()["location_name_history"] == history


def test_official_adoption_then_replacement_preserves_the_local_name_and_old_aliases() -> None:
    # A public rename can coincide with the local form without any phonological change.
    world = _world_with_attested_rename()
    site = world.get_location_by_id("loc_valley")
    local = site.generated_endonym
    assert local
    world.rename_location(site.id, local)  # Isolate public naming from any further sound change.
    for name in (local, "River Market", "Bridgehead"):
        if name != local:
            world.rename_location(site.id, name)
            assert local in site.aliases
        data = world.to_dict()
        rebuilt = World.from_dict(data)
        assert rebuilt.get_location_by_id(site.id).generated_endonym == local
        assert rebuilt.get_location_by_id(site.id).aliases == site.aliases
        assert rebuilt.to_dict()["grid"] == data["grid"]
        assert rebuilt.location_name_history == world.location_name_history
        world, site = rebuilt, rebuilt.get_location_by_id(site.id)


def test_local_form_known_to_be_empty_is_distinct_from_a_missing_legacy_field() -> None:
    payload = _world_with_attested_rename().to_dict()
    item = payload["grid"][0]
    item["generated_endonym"] = ""
    assert World.from_dict(payload).to_dict()["grid"] == payload["grid"]
    item.pop("generated_endonym")
    assert World.from_dict(payload).get_location_by_id(item["id"]).generated_endonym


def test_two_public_names_can_exchange_sites_without_a_transient_conflict_on_load() -> None:
    world = World()
    first, second = list(world.grid.values())[:2]
    a, b = first.canonical_name, second.canonical_name
    world.rename_location(first.id, "Temporary capital")
    world.rename_location(second.id, a)
    world.rename_location(first.id, b)
    data = world.to_dict()
    restored = World.from_dict(data)
    assert restored.get_location_by_id(first.id).canonical_name == b
    assert restored.get_location_by_id(second.id).canonical_name == a
    assert restored.get_location_by_name(a) is restored.get_location_by_id(second.id)
    assert restored.get_location_by_name(b) is restored.get_location_by_id(first.id)
    assert restored.to_dict()["grid"] == data["grid"]


def test_duplicate_grid_id_is_rejected_before_overlay() -> None:
    payload = World().to_dict()
    payload["grid"][1]["id"] = payload["grid"][0]["id"]
    with pytest.raises(ValueError, match="duplicate location id"):
        World.from_dict(payload)


def test_legacy_missing_name_history_seeds_only_the_initial_layer() -> None:
    payload = World().to_dict()
    payload.pop("location_name_history")
    world = World.from_dict(payload)
    assert world.location_name_history
    assert {entry.reason_key for entry in world.location_name_history} == {"initial_world_language"}
    assert World.from_dict(world.to_dict()).location_name_history == world.location_name_history


def test_saved_old_surface_is_not_replaced_by_a_new_generator_on_load() -> None:
    payload = World().to_dict()
    entry = next(item for item in payload["grid"] if item["id"] == "loc_the_grey_pass")
    entry["generated_endonym"] = "Older pronunciation"
    original_history = list(payload["location_name_history"])
    loaded = World.from_dict(payload)
    assert loaded.get_location_by_id("loc_the_grey_pass").generated_endonym == "Older pronunciation"
    assert loaded.to_dict()["location_name_history"] == original_history
