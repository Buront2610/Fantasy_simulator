"""
tests/test_save_load.py - Unit tests for save/load helpers.
"""

import json

import pytest

from fantasy_simulator.character_creator import CharacterCreator
from fantasy_simulator.content.setting_bundle import (
    LanguageDefinition,
    NamingRulesDefinition,
    RouteSeedDefinition,
    SettingBundle,
    SiteSeedDefinition,
    WorldDefinition,
)
from fantasy_simulator.world_event.models import EventResult
from fantasy_simulator.language.schema import SoundChangeRuleDefinition
from fantasy_simulator.persistence.migrations import CURRENT_VERSION
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.events import WorldEventRecord
from fantasy_simulator.world import World
from fantasy_simulator.reports import generate_monthly_report
from fantasy_simulator.ui.view_models import build_monthly_report_card_view


def _make_world(n_chars: int = 3) -> World:
    world = World()
    creator = CharacterCreator()
    import random
    rng = random.Random(42)
    for i in range(n_chars):
        char = creator.create_random(rng=rng)
        world.add_character(char, rng=rng)
    return world


def _bundle_with_rule_overrides() -> SettingBundle:
    return SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom Realm",
            lore_text="Custom lore",
            event_impact_rules={"meeting": {"mood": 7}},
            propagation_rules={"road_damage_from_danger": {"danger_threshold": 101, "road_penalty": 0}},
        ),
    )


def _bundle_with_language_evolution_contracts() -> SettingBundle:
    return SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom",
            lore_text="Custom lore",
            site_seeds=[
                SiteSeedDefinition(
                    location_id="loc_custom",
                    name="Custom",
                    description="Custom site.",
                    region_type="city",
                    x=0,
                    y=0,
                    language_key="custom_lang",
                ),
            ],
            languages=[
                LanguageDefinition(
                    language_key="custom_lang",
                    display_name="Custom Lang",
                    consonants=["g", "t", "n", "r"],
                    vowels=["a"],
                    seed_syllables=["gar", "ata", "tan"],
                    evolution_rule_pool=[
                        SoundChangeRuleDefinition(
                            rule_key="custom_lang.intervocalic_t_voicing",
                            source="t",
                            target="d",
                            before="vowel",
                            after="vowel",
                            position="medial",
                        ),
                        SoundChangeRuleDefinition(
                            rule_key="custom_lang.g_to_gh",
                            source="g",
                            target="gh",
                        ),
                    ],
                    evolution_interval_years=1,
                    inspiration_tags=["germanic_like"],
                )
            ],
            naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
        ),
    )


def _bundle_with_non_slug_route_locations() -> SettingBundle:
    return SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom Realm",
            lore_text="Custom lore",
            site_seeds=[
                SiteSeedDefinition(
                    location_id="hub_primary",
                    name="Clockwork Hub",
                    description="Primary site.",
                    region_type="city",
                    x=0,
                    y=0,
                ),
                SiteSeedDefinition(
                    location_id="hub_secondary",
                    name="Second Hub",
                    description="Secondary site.",
                    region_type="city",
                    x=1,
                    y=0,
                ),
            ],
            route_seeds=[
                RouteSeedDefinition(
                    route_id="route_hubs",
                    from_site_id="hub_primary",
                    to_site_id="hub_secondary",
                    route_type="road",
                ),
            ],
            naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
        ),
    )


def _language_semantics_snapshot(world: World) -> dict:
    return {
        "year": world.year,
        "status": world.language_status(),
        "history": [record.to_dict() for record in world.language_evolution_history],
        "runtime_states": {
            key: state.to_dict()
            for key, state in sorted(world._language_runtime_states.items())
        },
        "endonyms": {
            location_id: world.location_endonym(location_id)
            for location_id in sorted(world.location_ids)
        },
    }


def _simulator_payload(
    *,
    world: World | None = None,
    schema_version: int = CURRENT_VERSION,
    characters: list[dict] | None = None,
    history: list[dict] | None = None,
    events_per_year: int = 8,
    adventure_steps_per_year: int = 3,
    world_changes_per_year: int = 0,
) -> dict:
    return {
        "schema_version": schema_version,
        "world": (world or World()).to_dict(),
        "characters": list(characters or []),
        "events_per_year": events_per_year,
        "adventure_steps_per_year": adventure_steps_per_year,
        "world_changes_per_year": world_changes_per_year,
        "history": list(history or []),
    }


def _event_record_payload(
    *,
    record_id: str,
    kind: str = "meeting",
    description: str,
    year: int = 1000,
    month: int = 1,
    day: int = 1,
    absolute_day: int = 0,
    location_id: str | None = "loc_aethoria_capital",
    primary_actor_id: str | None = None,
    secondary_actor_ids: list[str] | None = None,
    severity: int = 2,
    tags: list[str] | None = None,
    impacts: list[dict] | None = None,
    **extra: object,
) -> dict:
    payload = {
        "record_id": record_id,
        "kind": kind,
        "year": year,
        "month": month,
        "day": day,
        "absolute_day": absolute_day,
        "location_id": location_id,
        "primary_actor_id": primary_actor_id,
        "secondary_actor_ids": list(secondary_actor_ids or []),
        "description": description,
        "severity": severity,
        "visibility": "public",
        "calendar_key": "",
        "tags": list(tags or []),
        "impacts": list(impacts or []),
    }
    payload.update(extra)
    return payload


def _write_payload(path, payload: dict) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


class TestSaveSimulation:
    def test_save_creates_file(self, tmp_path):
        path = tmp_path / "test_save.json"
        sim = Simulator(_make_world(), seed=0)
        result = save_simulation(sim, str(path))
        assert result is True
        assert path.exists()

    def test_save_produces_valid_json(self, tmp_path):
        path = tmp_path / "test_save.json"
        sim = Simulator(_make_world(), seed=0)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "world" in data
        assert "characters" in data
        assert "history" not in data
        assert "event_records" in data["world"]
        assert "event_log" not in data["world"]

    def test_simulator_to_dict_includes_schema_version(self):
        sim = Simulator(_make_world(), seed=0)

        payload = sim.to_dict()

        assert payload["schema_version"] == CURRENT_VERSION

    def test_save_returns_false_on_bad_path(self, tmp_path):
        sim = Simulator(_make_world(), seed=0)
        bad_path = str(tmp_path / "nonexistent_dir" / "file.json")
        result = save_simulation(sim, bad_path)
        assert result is False

    def test_save_failure_does_not_corrupt_existing_file(self, tmp_path, monkeypatch):
        path = tmp_path / "existing.json"
        path.write_text('{"ok": true}\n', encoding="utf-8")
        sim = Simulator(_make_world(), seed=0)

        def failing_dump(_payload, handle, **_kwargs):
            handle.write("{broken")
            raise OSError("simulated write failure")

        monkeypatch.setattr("fantasy_simulator.persistence.save_load.json.dump", failing_dump)

        result = save_simulation(sim, str(path))

        assert result is False
        assert path.read_text(encoding="utf-8") == '{"ok": true}\n'
        assert list(tmp_path.glob(".save-*.tmp")) == []


class TestLoadSimulation:
    def test_load_returns_simulator(self, tmp_path):
        path = tmp_path / "snapshot.json"
        sim = Simulator(_make_world(), seed=0)
        sim.run(years=1)
        save_simulation(sim, str(path))
        restored = load_simulation(str(path))
        assert restored is not None
        assert restored.world.name == sim.world.name
        assert len(restored.world.characters) == len(sim.world.characters)

    def test_load_returns_none_for_missing_file(self):
        result = load_simulation("/nonexistent/path/file.json")
        assert result is None

    def test_load_returns_none_for_invalid_json(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("not valid json {{{", encoding="utf-8")
        result = load_simulation(str(path))
        assert result is None

    def test_load_returns_none_for_malformed_data(self, tmp_path):
        path = tmp_path / "malformed.json"
        path.write_text('{"missing": "world key"}', encoding="utf-8")
        result = load_simulation(str(path))
        assert result is None

    @pytest.mark.parametrize("roster", [None, {}, "", [None], [False]])
    def test_malformed_roster_is_not_treated_as_an_empty_world(self, roster):
        data = Simulator(_make_world(), seed=18).to_dict()
        data["characters"] = roster
        with pytest.raises(ValueError, match="character"):
            Simulator.from_dict(data)

    def test_discarding_a_stale_era_projection_does_not_edit_the_callers_dictionary(self):
        data = Simulator(_make_world(), seed=7).to_dict()
        data["world"].update(era_runtime={"era_key": "ignored"}, world_scores={"safety": 0})
        before = json.dumps(data, sort_keys=True)
        after = Simulator.from_dict(data).to_dict()
        assert "era_runtime" not in after["world"] and "world_scores" not in after["world"]
        assert json.dumps(data, sort_keys=True) == before

    def test_round_trip_preserves_characters(self, tmp_path):
        path = tmp_path / "roundtrip.json"
        sim = Simulator(_make_world(n_chars=5), seed=7)
        sim.run(years=2)
        save_simulation(sim, str(path))
        restored = load_simulation(str(path))
        assert restored is not None
        original_names = sorted(c.name for c in sim.world.characters)
        restored_names = sorted(c.name for c in restored.world.characters)
        assert original_names == restored_names

    def test_round_trip_preserves_event_log(self, tmp_path):
        path = tmp_path / "events.json"
        sim = Simulator(_make_world(), seed=42)
        sim.run(years=3)
        save_simulation(sim, str(path))
        restored = load_simulation(str(path))
        assert restored is not None
        assert restored.world.event_log == sim.world.event_log

    def test_round_trip_preserves_bundle_backed_route_overlay_by_route_id(self, tmp_path):
        path = tmp_path / "blocked-route.json"
        sim = Simulator(World(), seed=0)
        route = sim.world.routes[1]
        route_id = route.route_id
        endpoints = {route.from_site_id, route.to_site_id}
        route.route_type = "trail"
        route.distance += 7
        route.blocked = True

        save_simulation(sim, str(path))
        restored = load_simulation(str(path))

        assert restored is not None
        restored_route = next(item for item in restored.world.routes if item.route_id == route_id)
        assert {restored_route.from_site_id, restored_route.to_site_id} == endpoints
        assert restored_route.route_type == "trail"
        assert restored_route.distance == route.distance
        assert restored_route.blocked is True
        assert {item.route_id for item in restored.world.routes} == {item.route_id for item in sim.world.routes}

    def test_round_trip_preserves_active_seasonal_deltas_for_month_end_revert(self, tmp_path):
        path = tmp_path / "seasonal-midmonth.json"
        sim = Simulator(World(), seed=0)
        mountain = next(loc for loc in sim.world.grid.values() if loc.region_type == "mountain")
        original_danger = mountain.danger
        sim._apply_seasonal_modifiers(1)
        assert mountain.danger > original_danger

        assert save_simulation(sim, str(path)) is True
        restored = load_simulation(str(path))

        assert restored is not None
        restored_mountain = restored.world.get_location_by_id(mountain.id)
        assert restored_mountain is not None
        assert restored_mountain.danger == mountain.danger
        restored._revert_seasonal_modifiers()
        assert restored_mountain.danger == original_danger

    def test_load_preserves_bundle_backed_route_overlay_when_payload_order_changes(self, tmp_path):
        path = tmp_path / "route-overlay-order.json"
        sim = Simulator(World(), seed=0)
        route = sim.world.routes[2]
        route_id = route.route_id
        endpoints = {route.from_site_id, route.to_site_id}
        route.blocked = True
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["world"]["routes"] = list(reversed(data["world"]["routes"]))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is not None
        restored_route = next(item for item in restored.world.routes if item.route_id == route_id)
        assert {restored_route.from_site_id, restored_route.to_site_id} == endpoints
        assert restored_route.blocked is True
        assert {item.route_id for item in restored.world.routes} == {item.route_id for item in sim.world.routes}

    def test_round_trip_preserves_bundle_backed_terrain_mutation(self, tmp_path):
        path = tmp_path / "mutated-terrain.json"
        sim = Simulator(World(), seed=0)
        assert sim.world.terrain_map is not None
        cell = sim.world.terrain_map.get(0, 0)
        assert cell is not None
        cell.biome = "swamp"
        cell.elevation = 77
        cell.moisture = 222
        cell.temperature = 91

        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        assert "terrain_map" in payload["world"]
        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.terrain_map is not None
        restored_cell = restored.world.terrain_map.get(0, 0)
        assert restored_cell is not None
        assert restored_cell.biome == "swamp"
        assert restored_cell.elevation == 77
        assert restored_cell.moisture == 222
        assert restored_cell.temperature == 91

    def test_save_load_preserves_mutated_bundle_terrain_and_route_overlay_together(self, tmp_path):
        path = tmp_path / "terrain-and-route-overlay.json"
        sim = Simulator(World(), seed=0)
        assert sim.world.terrain_map is not None
        cell = sim.world.terrain_map.get(0, 0)
        assert cell is not None
        cell.biome = "swamp"
        cell.elevation = 77
        route = sim.world.routes[1]
        route_id = route.route_id
        route.blocked = True
        site_count = len(sim.world.sites)
        route_ids = {item.route_id for item in sim.world.routes}

        save_simulation(sim, str(path))
        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.terrain_map is not None
        restored_cell = restored.world.terrain_map.get(0, 0)
        assert restored_cell is not None
        assert restored_cell.biome == "swamp"
        assert restored_cell.elevation == 77
        restored_route = next(item for item in restored.world.routes if item.route_id == route_id)
        assert restored_route.blocked is True
        assert len(restored.world.sites) == site_count
        assert {item.route_id for item in restored.world.routes} == route_ids

    def test_load_normalizes_bundle_backed_route_endpoint_aliases(self, tmp_path):
        path = tmp_path / "stale-bundle-route-endpoint.json"
        sim = Simulator(World(), seed=0)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        thornwood = next(
            location for location in data["world"]["grid"]
            if location["id"] == "loc_thornwood"
        )
        thornwood["id"] = "legacy_thornwood_id"
        route = next(
            item for item in data["world"]["routes"]
            if item["from_site_id"] == "loc_thornwood" or item["to_site_id"] == "loc_thornwood"
        )
        if route["from_site_id"] == "loc_thornwood":
            route["from_site_id"] = "legacy_thornwood_id"
        else:
            route["to_site_id"] = "legacy_thornwood_id"
        route["blocked"] = True
        route_id = route["route_id"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is not None
        restored_route = next(route for route in restored.world.routes if route.route_id == route_id)
        assert restored_route.blocked is True
        assert "legacy_thornwood_id" not in {restored_route.from_site_id, restored_route.to_site_id}
        assert "loc_thornwood" in {restored_route.from_site_id, restored_route.to_site_id}

    def test_load_repairs_route_event_location_metadata_from_current_schema_payload(self, tmp_path):
        path = tmp_path / "stale-route-event-location-metadata.json"
        world = World(name="Custom")
        world.setting_bundle = _bundle_with_non_slug_route_locations()
        sim = Simulator(world, seed=0)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data["schema_version"] == CURRENT_VERSION

        stale_origin = "loc_clockwork_hub"
        stale_destination = "loc_second_hub"
        data["world"]["event_records"] = [
            _event_record_payload(
                record_id="route_event_stale_locations",
                kind="route_blocked",
                description="The road between the hubs was blocked.",
                year=world.year,
                month=3,
                location_id=stale_origin,
                severity=3,
                tags=[
                    "world_change",
                    f"location:{stale_origin}",
                    f"location:{stale_destination}",
                ],
                impacts=[
                    {
                        "target_type": "location",
                        "target_id": stale_origin,
                        "attribute": "traffic",
                        "old_value": 40,
                        "new_value": 20,
                        "delta": -20,
                    },
                    {
                        "target_type": "location",
                        "target_id": stale_destination,
                        "attribute": "safety",
                        "old_value": 65,
                        "new_value": 55,
                        "delta": -10,
                    },
                    {
                        "target_type": "location",
                        "target_id": "loc_unknown_outpost",
                        "attribute": "danger",
                        "old_value": 10,
                        "new_value": 20,
                        "delta": 10,
                    },
                ],
                render_params={
                    "route_id": "route_hubs",
                    "location_id": stale_origin,
                    "from_location_id": stale_origin,
                    "to_location_id": stale_destination,
                    "endpoint_location_ids": [stale_origin, stale_destination],
                },
            )
        ]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is not None
        record = restored.world.event_records[0]
        assert record.location_id == "hub_primary"
        assert record.render_params["location_id"] == "hub_primary"
        assert record.render_params["from_location_id"] == "hub_primary"
        assert record.render_params["to_location_id"] == "hub_secondary"
        assert record.render_params["endpoint_location_ids"] == ["hub_primary", "hub_secondary"]
        assert "location:hub_primary" in record.tags
        assert "location:hub_secondary" in record.tags
        assert f"location:{stale_origin}" not in record.tags
        assert f"location:{stale_destination}" not in record.tags
        assert [impact["target_id"] for impact in record.impacts] == ["hub_primary", "hub_secondary"]
        assert all(impact["target_id"] != "loc_unknown_outpost" for impact in record.impacts)
        assert restored.world.get_events_by_location("hub_primary") == [record]
        assert restored.world.get_events_by_location("hub_secondary") == [record]
        assert restored.world.get_events_by_location(stale_origin) == []
        assert restored.world.get_events_by_location(stale_destination) == []

        monthly_report = generate_monthly_report(restored.world, world.year, 3)
        assert {entry.location_id for entry in monthly_report.location_entries} == {
            "hub_primary",
            "hub_secondary",
        }
        assert all(entry.event_count == 1 for entry in monthly_report.location_entries)

        card = build_monthly_report_card_view(restored.world, world.year, 3)
        assert "Clockwork Hub" in card.highlighted_locations
        assert "Second Hub" in card.highlighted_locations

    def test_load_returns_none_for_invalid_bundle_backed_blocked_route_state(self, tmp_path):
        path = tmp_path / "invalid-blocked-route.json"
        sim = Simulator(World(), seed=0)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["world"]["routes"][0]["blocked"] = "false"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_old_save_without_schema_version_migrates_to_v3(self, tmp_path):
        path = tmp_path / "old_save.json"
        old_save = {
            "characters": [
                {
                    "name": "Aldric",
                    "age": 25,
                    "gender": "Male",
                    "race": "Human",
                    "job": "Warrior",
                    "location": "Aethoria Capital",
                },
            ],
            "world": {
                "name": "Aethoria",
                "year": 1000,
                "grid": [
                    {
                        "name": "Aethoria Capital",
                        "description": "The capital.",
                        "region_type": "city",
                        "x": 2,
                        "y": 2,
                    },
                ],
                "event_records": [],
            },
            "history": [],
        }
        path.write_text(json.dumps(old_save), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.characters[0].location_id == "loc_aethoria_capital"
        assert restored.world.characters[0].favorite is False
        capital = restored.world.get_location_by_id("loc_aethoria_capital")
        assert capital is not None
        assert capital.safety == 80
        assert capital.danger == 15
        assert restored.world.get_location_by_id("loc_thornwood") is not None

    def test_corrupted_rng_state_does_not_crash(self, tmp_path):
        """If rng_state is tampered with, loading should still succeed."""
        path = tmp_path / "tampered.json"
        sim = Simulator(_make_world(), seed=1)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["rng_state"] = "INVALID_STATE_DATA"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        restored = load_simulation(str(path))
        assert restored is not None  # Should not crash

    def test_world_change_budget_roundtrips(self, tmp_path):
        path = tmp_path / "world_change_budget.json"
        sim = Simulator(_make_world(), events_per_year=0, world_changes_per_year=7, seed=1)

        assert save_simulation(sim, str(path)) is True
        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.events_per_year == 0
        assert restored.world_changes_per_year == 7

    def test_load_returns_none_for_duplicate_character_ids(self, tmp_path):
        path = tmp_path / "duplicate_ids.json"
        duplicate_save = {
            "schema_version": 3,
            "world": {
                "name": "Aethoria",
                "lore": "Test lore",
                "width": 5,
                "height": 5,
                "year": 1000,
                "grid": [loc.to_dict() for loc in World().grid.values()],
                "event_log": [],
                "event_records": [],
                "active_adventures": [],
                "completed_adventures": [],
            },
            "characters": [
                {
                    "char_id": "dup1",
                    "name": "Aldric",
                    "age": 25,
                    "gender": "Male",
                    "race": "Human",
                    "job": "Warrior",
                    "location_id": "loc_aethoria_capital",
                },
                {
                    "char_id": "dup1",
                    "name": "Lyra",
                    "age": 22,
                    "gender": "Female",
                    "race": "Elf",
                    "job": "Mage",
                    "location_id": "loc_thornwood",
                },
            ],
            "events_per_year": 8,
            "adventure_steps_per_year": 3,
            "history": [],
        }
        path.write_text(json.dumps(duplicate_save), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_duplicate_event_record_ids(self, tmp_path):
        path = tmp_path / "duplicate_event_ids.json"
        world_payload = World().to_dict()
        world_payload["event_records"] = [
            _event_record_payload(
                record_id="dup_event",
                kind="battle",
                description="First",
                location_id="loc_thornwood",
            ),
            _event_record_payload(
                record_id="dup_event",
                kind="journey",
                description="Second",
                day=2,
                location_id="loc_thornwood",
                severity=1,
            ),
        ]
        duplicate_save = _simulator_payload(world=World())
        duplicate_save["world"] = world_payload
        _write_payload(path, duplicate_save)

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_duplicate_serialized_route_pairs(self, tmp_path):
        from fantasy_simulator.world import LocationState
        from fantasy_simulator.terrain import RouteEdge

        path = tmp_path / "duplicate_routes.json"
        world = World(_skip_defaults=True, width=3, height=1)
        for x, (loc_id, name) in enumerate(
            [("loc_alpha", "Alpha"), ("loc_bravo", "Bravo"), ("loc_charlie", "Charlie")]
        ):
            defaults = world.location_state_defaults(loc_id, "village")
            world._register_location(
                LocationState(
                    id=loc_id,
                    canonical_name=name,
                    description=f"{name} description",
                    region_type="village",
                    x=x,
                    y=0,
                    **defaults,
                )
            )
        world._build_terrain_from_grid()
        world.routes = [
            RouteEdge("route_alpha_bravo", "loc_alpha", "loc_bravo", "road"),
            RouteEdge("route_bravo_charlie", "loc_bravo", "loc_charlie", "road"),
        ]
        world._rebuild_route_index()
        world.atlas_layout = world._build_atlas_layout_from_current_state()
        duplicate_save = {
            "schema_version": CURRENT_VERSION,
            "world": world.to_dict(),
            "characters": [],
            "events_per_year": 0,
            "adventure_steps_per_year": 0,
            "history": [],
        }
        duplicate = dict(duplicate_save["world"]["routes"][0])
        duplicate["route_id"] = "route_duplicate"
        duplicate_save["world"]["routes"].append(duplicate)
        path.write_text(json.dumps(duplicate_save), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_malformed_serialized_route_scalars(self, tmp_path):
        from fantasy_simulator.world import LocationState
        from fantasy_simulator.terrain import RouteEdge

        path = tmp_path / "malformed_routes.json"
        world = World(_skip_defaults=True, width=2, height=1)
        for x, (loc_id, name) in enumerate([("loc_alpha", "Alpha"), ("loc_bravo", "Bravo")]):
            defaults = world.location_state_defaults(loc_id, "village")
            world._register_location(
                LocationState(
                    id=loc_id,
                    canonical_name=name,
                    description=f"{name} description",
                    region_type="village",
                    x=x,
                    y=0,
                    **defaults,
                )
            )
        world.routes = [RouteEdge("route_alpha_bravo", "loc_alpha", "loc_bravo", "road")]
        world._build_terrain_from_grid()
        world.routes = [RouteEdge("route_alpha_bravo", "loc_alpha", "loc_bravo", "road")]
        world._rebuild_route_index()
        world.atlas_layout = world._build_atlas_layout_from_current_state()
        payload = {
            "schema_version": CURRENT_VERSION,
            "world": world.to_dict(),
            "characters": [],
            "events_per_year": 0,
            "adventure_steps_per_year": 0,
            "history": [],
        }
        payload["world"]["routes"][0]["route_id"] = 123
        payload["world"]["routes"][0]["from_site_id"] = ["loc_alpha"]
        payload["world"]["routes"][0]["route_type"] = 9
        payload["world"]["routes"][0]["distance"] = "7"
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_duplicate_bundle_backed_route_state_entries(self, tmp_path):
        path = tmp_path / "duplicate-bundle-route-state.json"
        sim = Simulator(World(), seed=0)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        duplicate = dict(data["world"]["routes"][0])
        data["world"]["routes"].append(duplicate)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_bundle_backed_unknown_route_overlay(self, tmp_path):
        path = tmp_path / "unknown-bundle-route.json"
        sim = Simulator(World(), seed=0)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        unknown_route = dict(data["world"]["routes"][0])
        unknown_route["route_id"] = "route_not_in_bundle"
        data["world"]["routes"].append(unknown_route)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_bundle_backed_route_overlay_with_mismatched_endpoints(self, tmp_path):
        path = tmp_path / "bundle-route-endpoints.json"
        sim = Simulator(World(), seed=0)
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["world"]["routes"][0]["from_site_id"] = "loc_thornwood"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_incomplete_bundle_backed_terrain_snapshot(self, tmp_path):
        path = tmp_path / "incomplete-bundle-terrain.json"
        sim = Simulator(World(), seed=0)
        assert sim.world.terrain_map is not None
        cell = sim.world.terrain_map.get(0, 0)
        assert cell is not None
        cell.biome = "swamp"
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["world"]["terrain_map"]["cells"].pop()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_returns_none_for_duplicate_bundle_backed_terrain_cell(self, tmp_path):
        path = tmp_path / "duplicate-bundle-terrain-cell.json"
        sim = Simulator(World(), seed=0)
        assert sim.world.terrain_map is not None
        cell = sim.world.terrain_map.get(0, 0)
        assert cell is not None
        cell.biome = "swamp"
        save_simulation(sim, str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["world"]["terrain_map"]["cells"].append(dict(data["world"]["terrain_map"]["cells"][0]))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

        restored = load_simulation(str(path))

        assert restored is None

    def test_load_custom_bundle_recovers_legacy_character_location_names_via_embedded_bundle(self, tmp_path):
        path = tmp_path / "custom-bundle-location.json"
        sim = Simulator(World(name="Custom"), seed=0)
        sim.world.setting_bundle = SettingBundle(
            schema_version=1,
            world_definition=WorldDefinition(
                world_key="custom",
                display_name="Custom",
                lore_text="Custom lore",
                site_seeds=[
                    SiteSeedDefinition(
                        location_id="hub_primary",
                        name="Clockwork Hub",
                        description="A custom site with a non-slug ID.",
                        region_type="city",
                        x=0,
                        y=0,
                    ),
                ],
                naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
            ),
        )
        payload = sim.to_dict()
        payload["schema_version"] = CURRENT_VERSION
        payload["characters"] = [
            {
                "char_id": "char_1",
                "name": "Aldric",
                "age": 25,
                "gender": "Male",
                "race": "Human",
                "job": "Warrior",
                "location": "Clockwork Hub",
            }
        ]
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.characters[0].location_id == "hub_primary"

    def test_load_preserves_explicitly_disconnected_bundle_travel_contract(self, tmp_path):
        path = tmp_path / "disconnected-bundle.json"
        sim = Simulator(World(name="Disconnected", width=2, height=1), seed=0)
        sim.world.setting_bundle = SettingBundle(
            schema_version=1,
            world_definition=WorldDefinition(
                world_key="disconnected",
                display_name="Disconnected",
                lore_text="No roads",
                site_seeds=[
                    SiteSeedDefinition(
                        location_id="loc_one",
                        name="One",
                        description="",
                        region_type="city",
                        x=0,
                        y=0,
                    ),
                    SiteSeedDefinition(
                        location_id="loc_two",
                        name="Two",
                        description="",
                        region_type="village",
                        x=1,
                        y=0,
                    ),
                ],
                route_seeds=[],
                naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
            ),
        )
        save_simulation(sim, str(path))

        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.routes == []
        assert restored.world.get_neighboring_locations("loc_one") == []
        assert restored.world.get_travel_neighboring_locations("loc_one") == []
        assert restored.world.reachable_location_ids("loc_one") == []

    def test_migration_uses_embedded_custom_bundle_for_legacy_location_recovery(self, tmp_path):
        path = tmp_path / "legacy-custom-bundle.json"
        legacy_payload = {
            "schema_version": 1,
            "world": {
                "name": "Custom",
                "lore": "Custom lore",
                "width": 1,
                "height": 1,
                "year": 1000,
                "grid": [
                    {
                        "name": "Clockwork Hub",
                        "description": "A custom site with a non-slug ID.",
                        "region_type": "city",
                        "x": 0,
                        "y": 0,
                    }
                ],
                "event_records": [],
                "setting_bundle": {
                    "schema_version": 1,
                    "world_definition": {
                        "world_key": "custom",
                        "display_name": "Custom",
                        "lore_text": "Custom lore",
                        "site_seeds": [
                            {
                                "location_id": "hub_primary",
                                "name": "Clockwork Hub",
                                "description": "A custom site with a non-slug ID.",
                                "region_type": "city",
                                "x": 0,
                                "y": 0,
                            }
                        ],
                        "naming_rules": {
                            "last_names": ["Fallback"],
                        },
                    },
                },
            },
            "characters": [
                {
                    "char_id": "char_1",
                    "name": "Aldric",
                    "age": 25,
                    "gender": "Male",
                    "race": "Human",
                    "job": "Warrior",
                    "location": "Clockwork Hub",
                }
            ],
            "history": [],
        }
        path.write_text(json.dumps(legacy_payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.get_location_by_id("hub_primary") is not None
        assert restored.world.get_location_by_id("loc_aethoria_capital") is None
        assert restored.world.characters[0].location_id == "hub_primary"

    def test_current_schema_load_remaps_legacy_fallback_slug_ids_to_bundle_ids(self, tmp_path):
        path = tmp_path / "current-custom-bundle.json"
        payload = {
            "schema_version": CURRENT_VERSION,
            "world": {
                "name": "Custom",
                "lore": "Custom lore",
                "width": 1,
                "height": 1,
                "year": 1000,
                "grid": [
                    {
                        "id": "loc_clockwork_hub",
                        "name": "Clockwork Hub",
                        "description": "A custom site with a non-slug ID.",
                        "region_type": "city",
                        "x": 0,
                        "y": 0,
                    }
                ],
                "event_log": [],
                "event_records": [
                    {
                        "record_id": "rec_1",
                        "kind": "meeting",
                        "year": 1000,
                        "month": 1,
                        "day": 1,
                        "location_id": "loc_clockwork_hub",
                    }
                ],
                "active_adventures": [
                    {
                        "character_id": "char_1",
                        "character_name": "Aldric",
                        "origin": "loc_clockwork_hub",
                        "destination": "loc_clockwork_hub",
                        "year_started": 1000,
                    }
                ],
                "completed_adventures": [],
                "terrain_map": {
                    "width": 1,
                    "height": 1,
                    "cells": [
                        {
                            "x": 0,
                            "y": 0,
                            "biome": "plains",
                            "elevation": 128,
                            "moisture": 128,
                            "temperature": 128,
                        }
                    ],
                },
                "sites": [
                    {
                        "location_id": "loc_clockwork_hub",
                        "x": 0,
                        "y": 0,
                        "site_type": "city",
                        "importance": 50,
                    }
                ],
                "routes": [
                    {
                        "route_id": "route_001",
                        "from_site_id": "loc_clockwork_hub",
                        "to_site_id": "loc_clockwork_hub",
                        "route_type": "road",
                        "distance": 1,
                        "blocked": False,
                    }
                ],
                "setting_bundle": {
                    "schema_version": 1,
                    "world_definition": {
                        "world_key": "custom",
                        "display_name": "Custom",
                        "lore_text": "Custom lore",
                        "site_seeds": [
                            {
                                "location_id": "hub_primary",
                                "name": "Clockwork Hub",
                                "description": "A custom site with a non-slug ID.",
                                "region_type": "city",
                                "x": 0,
                                "y": 0,
                            }
                        ],
                        "naming_rules": {
                            "last_names": ["Fallback"],
                        },
                    },
                },
            },
            "characters": [
                {
                    "char_id": "char_1",
                    "name": "Aldric",
                    "age": 25,
                    "gender": "Male",
                    "race": "Human",
                    "job": "Warrior",
                    "location_id": "loc_clockwork_hub",
                }
            ],
            "history": [],
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.get_location_by_id("hub_primary") is not None
        assert restored.world.characters[0].location_id == "hub_primary"
        assert restored.world.event_records[0].location_id == "hub_primary"
        assert restored.world.active_adventures[0].origin == "hub_primary"
        assert restored.world.sites[0].location_id == "hub_primary"
        assert restored.world.routes == []
        assert restored.world.get_neighboring_locations("hub_primary") == []

    def test_migration_lifts_text_only_legacy_event_log_into_canonical_event_records(self, tmp_path):
        path = tmp_path / "legacy-event-log-only.json"
        world = World()
        payload = {
            "schema_version": CURRENT_VERSION - 1,
            "world": world.to_dict(),
            "characters": [],
            "history": [],
        }
        payload["world"]["event_records"] = []
        payload["world"]["event_log"] = ["Year 1000: A legacy omen spread through the capital."]
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert len(restored.world.event_records) == 1
        assert restored.world.event_records[0].description == payload["world"]["event_log"][0]
        assert "legacy_event_log_entry" not in restored.world.event_records[0].to_dict()
        restored.world.record_event(
            WorldEventRecord(
                record_id="rec_new",
                kind="meeting",
                year=restored.world.year,
                month=1,
                day=1,
                description="A new structured event.",
            )
        )
        projected_log = list(restored.world.event_log)
        assert any(payload["world"]["event_log"][0] in entry for entry in projected_log)
        assert any("A new structured event." in entry for entry in projected_log)

    def test_migration_lifts_legacy_history_into_canonical_event_records(self, tmp_path):
        path = tmp_path / "legacy-history-only.json"
        world = World()
        payload = {
            "schema_version": CURRENT_VERSION - 1,
            "world": world.to_dict(),
            "characters": [],
            "history": [
                {
                    "description": "A legacy battle occurred.",
                    "affected_characters": ["char_1"],
                    "stat_changes": {"char_1": {"strength": -2}},
                    "event_type": "battle",
                    "year": 1000,
                    "metadata": {"source": "legacy"},
                }
            ],
        }
        payload["world"]["event_records"] = []
        payload["world"]["event_log"] = []
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert len(restored.world.event_records) == 1
        assert restored.world.event_records[0].kind == "battle"
        assert restored.world.event_records[0].primary_actor_id == "char_1"

    def test_current_schema_event_records_take_precedence_over_stale_event_log(self, tmp_path):
        path = tmp_path / "current-schema-stale-event-log.json"
        payload = _simulator_payload()
        payload["world"]["event_records"] = [
            _event_record_payload(
                record_id="canonical_001",
                month=2,
                day=3,
                absolute_day=33,
                description="A canonical meeting should be displayed.",
            )
        ]
        payload["world"]["event_log"] = ["Year 999: A stale event-log line should not survive."]
        _write_payload(path, payload)

        restored = load_simulation(str(path))

        assert restored is not None
        assert [record.record_id for record in restored.world.event_records] == ["canonical_001"]
        projected_log = list(restored.world.event_log)
        assert len(projected_log) == 1
        assert "A canonical meeting should be displayed." in projected_log[0]
        assert "stale event-log line" not in projected_log[0]

    def test_load_current_schema_backfills_watched_tags_for_untagged_canonical_records(self, tmp_path):
        path = tmp_path / "current-schema-untagged-watch.json"
        hero = {
            "char_id": "char_hero",
            "name": "Hero",
            "age": 25,
            "gender": "Male",
            "race": "Human",
            "job": "Warrior",
            "location_id": "loc_aethoria_capital",
            "favorite": True,
        }
        payload = _simulator_payload(characters=[hero])
        payload["world"]["event_records"] = [
            _event_record_payload(
                record_id="untagged_watch_001",
                month=3,
                primary_actor_id="char_hero",
                description="Old canonical record without watched tags.",
            )
        ]
        _write_payload(path, payload)

        restored = load_simulation(str(path))

        assert restored is not None
        restored.world.characters[0].favorite = False
        report = generate_monthly_report(restored.world, 1000, 3)
        assert f"{restored.world.WATCHED_ACTOR_TAG_PREFIX}char_hero" in restored.world.event_records[0].tags
        assert restored.world.WATCHED_ACTOR_INFERRED_TAG in restored.world.event_records[0].tags
        assert [entry.name for entry in report.character_entries] == ["Hero"]

    def test_migration_lifts_mixed_legacy_history_and_event_log_into_canonical_event_records(self, tmp_path):
        path = tmp_path / "legacy-mixed-event-adapters.json"
        payload = _simulator_payload(
            schema_version=CURRENT_VERSION - 1,
            history=[
                {
                    "description": "A legacy battle occurred.",
                    "affected_characters": ["char_1"],
                    "stat_changes": {"char_1": {"strength": -2}},
                    "event_type": "battle",
                    "year": 1000,
                    "metadata": {"source": "legacy"},
                }
            ],
        )
        payload["world"]["event_records"] = []
        payload["world"]["event_log"] = ["Year 1000: A legacy omen spread through the capital."]
        _write_payload(path, payload)

        restored = load_simulation(str(path))

        assert restored is not None
        assert len(restored.world.event_records) == 2
        assert {record.kind for record in restored.world.event_records} == {"battle", "legacy_event_log"}
        assert any(record.primary_actor_id == "char_1" for record in restored.world.event_records)
        assert any(
            payload["world"]["event_log"][0] in entry
            for entry in restored.world.event_log
        )

    def test_migration_merges_existing_canonical_records_with_legacy_adapters(self, tmp_path):
        path = tmp_path / "legacy-mixed-with-canonical.json"
        payload = _simulator_payload(
            schema_version=CURRENT_VERSION - 1,
            history=[
                {
                    "description": "A legacy battle occurred.",
                    "affected_characters": ["char_1"],
                    "stat_changes": {"char_1": {"strength": -2}},
                    "event_type": "battle",
                    "year": 1000,
                    "metadata": {"source": "legacy"},
                }
            ],
        )
        payload["world"]["event_records"] = [
            _event_record_payload(
                record_id="existing_001",
                month=4,
                day=2,
                primary_actor_id="char_existing",
                description="A canonical meeting already exists.",
            )
        ]
        payload["world"]["event_log"] = ["Year 1000: A legacy omen spread through the capital."]
        _write_payload(path, payload)

        restored = load_simulation(str(path))

        assert restored is not None
        assert len(restored.world.event_records) == 3
        assert {record.kind for record in restored.world.event_records} == {
            "meeting", "battle", "legacy_event_log",
        }
        assert any(record.record_id == "existing_001" for record in restored.world.event_records)
        assert any(
            record.description == "A canonical meeting already exists."
            for record in restored.world.event_records
        )

    def test_migration_preserves_repeated_legacy_adapters_while_skipping_already_migrated_duplicates(self, tmp_path):
        path = tmp_path / "legacy-repeated-adapters.json"
        world = World()
        repeated_history_item = {
            "description": "A repeated legacy battle occurred.",
            "affected_characters": ["char_1"],
            "stat_changes": {"char_1": {"strength": -1}},
            "event_type": "battle",
            "year": 1000,
            "metadata": {"source": "legacy"},
        }
        repeated_log_entry = "Year 1000: A repeated legacy omen spread through the capital."
        payload = _simulator_payload(
            world=world,
            schema_version=CURRENT_VERSION - 1,
            history=[dict(repeated_history_item), dict(repeated_history_item)],
        )
        payload["world"]["event_records"] = [
            _event_record_payload(
                record_id="legacy_history_000001",
                kind="battle",
                description=repeated_history_item["description"],
                location_id=None,
                primary_actor_id="char_1",
                severity=1,
            ),
            _event_record_payload(
                record_id="legacy_event_log_000001",
                kind="legacy_event_log",
                description=repeated_log_entry,
                location_id=None,
                severity=1,
                tags=["legacy_event_log"],
            ),
        ]
        payload["world"]["event_log"] = [repeated_log_entry, repeated_log_entry]
        _write_payload(path, payload)

        restored = load_simulation(str(path))

        assert restored is not None
        battle_records = [record for record in restored.world.event_records if record.kind == "battle"]
        legacy_log_records = [
            record for record in restored.world.event_records if record.kind == "legacy_event_log"
        ]
        assert len(battle_records) == 2
        assert len(legacy_log_records) == 2
        assert len(restored.world.event_records) == 4

    def test_save_load_preserves_non_default_bundle_rule_overrides(self, tmp_path):
        path = tmp_path / "custom-rules.json"
        sim = Simulator(World(name="Custom"), seed=0)
        sim.world.setting_bundle = _bundle_with_rule_overrides()

        assert save_simulation(sim, str(path)) is True

        restored = load_simulation(str(path))

        assert restored is not None
        assert restored.world.setting_bundle.world_definition.event_impact_rules == {"meeting": {"mood": 7}}
        assert restored.world.setting_bundle.world_definition.propagation_rules == {
            "road_damage_from_danger": {"danger_threshold": 101, "road_penalty": 0}
        }

    def test_save_load_preserves_language_evolution_history(self, tmp_path):
        path = tmp_path / "language-evolution.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = SettingBundle(
            schema_version=1,
            world_definition=WorldDefinition(
                world_key="custom",
                display_name="Custom",
                lore_text="Custom lore",
                site_seeds=[
                    SiteSeedDefinition(
                        location_id="loc_custom",
                        name="Custom",
                        description="Custom site.",
                        region_type="city",
                        x=0,
                        y=0,
                        language_key="custom_lang",
                    ),
                ],
                languages=[
                    LanguageDefinition(
                        language_key="custom_lang",
                        display_name="Custom Lang",
                        seed_syllables=["tor", "sel", "mar"],
                        evolution_rule_pool=[
                            SoundChangeRuleDefinition(
                                rule_key="custom_lang.rhotic_drift",
                                source="r",
                                target="rh",
                            )
                        ],
                        evolution_interval_years=2,
                    )
                ],
                naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
            ),
        )
        sim = Simulator(world, seed=0)
        sim.advance_years(2)

        assert save_simulation(sim, str(path)) is True
        restored = load_simulation(str(path))

        assert restored is not None
        assert len(restored.world.language_evolution_history) == 1
        assert restored.world.language_evolution_history[0].language_key == "custom_lang"
        assert restored.world.language_status()[0]["sound_shifts"].get("r") == "rh"

    @pytest.mark.parametrize("keep_runtime_states", [True, False])
    def test_load_simulation_restores_evolved_language_aliases_across_persistence_paths(
        self,
        tmp_path,
        keep_runtime_states,
    ):
        path = tmp_path / f"language-aliases-{keep_runtime_states}.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = SettingBundle(
            schema_version=1,
            world_definition=WorldDefinition(
                world_key="custom",
                display_name="Custom",
                lore_text="Custom lore",
                site_seeds=[
                    SiteSeedDefinition(
                        location_id="loc_custom",
                        name="Custom",
                        description="Custom site.",
                        region_type="city",
                        x=0,
                        y=0,
                        language_key="custom_lang",
                    ),
                ],
                languages=[
                    LanguageDefinition(
                        language_key="custom_lang",
                        display_name="Custom Lang",
                        seed_syllables=["tor", "sel", "mar"],
                        evolution_rule_pool=[
                            SoundChangeRuleDefinition(
                                rule_key="custom_lang.rhotic_drift",
                                source="r",
                                target="rh",
                            )
                        ],
                        evolution_interval_years=2,
                    )
                ],
                naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
            ),
        )
        sim = Simulator(world, seed=0)
        sim.advance_years(2)
        expected_endonym = sim.world.location_endonym("loc_custom")

        assert expected_endonym is not None
        assert save_simulation(sim, str(path)) is True

        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["world"]["grid"][0]["aliases"] = []
        if not keep_runtime_states:
            payload["world"]["language_runtime_states"] = {}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

        restored = load_simulation(str(path))

        assert restored is not None
        location = restored.world.get_location_by_id("loc_custom")
        assert location is not None
        assert restored.world.location_endonym("loc_custom") == expected_endonym
        assert location.generated_endonym == expected_endonym
        assert expected_endonym not in location.aliases

    def test_save_load_preserves_language_semantics_with_runtime_state_payload(self, tmp_path):
        path = tmp_path / "language-runtime-state.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = _bundle_with_language_evolution_contracts()
        world.advance_time(2)
        baseline = _language_semantics_snapshot(world)

        assert save_simulation(Simulator(world, seed=0), str(path)) is True

        restored = load_simulation(str(path))

        assert restored is not None
        assert _language_semantics_snapshot(restored.world) == baseline

    def test_save_load_replays_language_semantics_when_runtime_state_payload_is_missing(self, tmp_path):
        path = tmp_path / "language-history-only.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = _bundle_with_language_evolution_contracts()
        world.advance_time(2)
        baseline = _language_semantics_snapshot(world)

        assert save_simulation(Simulator(world, seed=0), str(path)) is True
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["world"].pop("language_runtime_states", None)
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert _language_semantics_snapshot(restored.world) == baseline

    def test_save_load_heals_stale_language_runtime_states_from_history(self, tmp_path):
        path = tmp_path / "language-stale-runtime-state.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = _bundle_with_language_evolution_contracts()
        world.advance_time(2)
        baseline = _language_semantics_snapshot(world)

        assert save_simulation(Simulator(world, seed=0), str(path)) is True
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["world"]["language_runtime_states"] = {
            "custom_lang": {
                "language_key": "custom_lang",
                "applied_rules": [],
                "derived_name_stems": [],
                "derived_toponym_suffixes": [],
            }
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert _language_semantics_snapshot(restored.world) == baseline

    def test_language_evolution_history_takes_precedence_over_conflicting_runtime_state(self, tmp_path):
        path = tmp_path / "language-conflicting-runtime-state.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = _bundle_with_language_evolution_contracts()
        world.advance_time(2)
        baseline = _language_semantics_snapshot(world)

        assert save_simulation(Simulator(world, seed=0), str(path)) is True
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["world"]["language_runtime_states"] = {
            "custom_lang": {
                "language_key": "custom_lang",
                "applied_rules": [
                    {
                        "rule_key": "custom_lang.conflicting_runtime_cache",
                        "source": "g",
                        "target": "q",
                    }
                ],
                "derived_name_stems": ["conflict"],
                "derived_toponym_suffixes": ["cache"],
            }
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

        restored = load_simulation(str(path))

        assert restored is not None
        assert _language_semantics_snapshot(restored.world) == baseline
        status = restored.world.language_status()[0]
        assert "conflicting_runtime_cache" not in status["sound_shifts"]

    def test_save_load_preserves_language_semantics_after_non_language_bundle_update(self, tmp_path):
        path = tmp_path / "language-after-non-language-bundle-update.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = _bundle_with_language_evolution_contracts()
        world.advance_time(1)
        updated_bundle = SettingBundle.from_dict(world.setting_bundle.to_dict())
        updated_bundle.world_definition.lore_text = "Updated lore only"
        world.apply_setting_bundle(updated_bundle)
        baseline = _language_semantics_snapshot(world)

        assert save_simulation(Simulator(world, seed=0), str(path)) is True

        restored = load_simulation(str(path))

        assert restored is not None
        assert _language_semantics_snapshot(restored.world) == baseline

    def test_save_load_preserves_generated_endonym_for_incompatible_serialized_grid(self, tmp_path):
        path = tmp_path / "language-incompatible-grid-endonym.json"
        world = World(name="Custom", year=1000)
        world.setting_bundle = _bundle_with_language_evolution_contracts()
        sim = Simulator(world, seed=0)

        assert save_simulation(sim, str(path)) is True

        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["world"]["grid"][0]["id"] = "legacy_loc_custom"
        payload["world"]["grid"][0]["canonical_name"] = "Legacy Custom"
        payload["world"]["grid"][0]["name"] = "Legacy Custom"
        payload["world"]["grid"][0]["generated_endonym"] = "Legacy Endonym"
        payload["world"]["grid"][0]["aliases"] = ["Legacy Endonym", "Traveler's Rest"]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

        restored = load_simulation(str(path))

        assert restored is not None
        legacy_location = restored.world.get_location_by_id("legacy_loc_custom")
        assert legacy_location is not None
        assert legacy_location.generated_endonym == "Legacy Endonym"
        assert legacy_location.aliases == ["Traveler's Rest"]

    def test_load_legacy_save_without_bundle_preserves_serialized_generated_endonym(self, tmp_path):
        path = tmp_path / "legacy-no-bundle-endonym.json"
        sim = Simulator(World(), seed=0)

        assert save_simulation(sim, str(path)) is True

        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["world"].pop("setting_bundle", None)
        thornwood = next(
            location for location in payload["world"]["grid"]
            if location["id"] == "loc_thornwood"
        )
        thornwood["generated_endonym"] = "OldGenerated"
        thornwood["aliases"] = ["OldGenerated", "Deepwood"]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)

        restored = load_simulation(str(path))

        assert restored is not None
        location = restored.world.get_location_by_id("loc_thornwood")
        assert location is not None
        assert location.generated_endonym == "OldGenerated"
        assert location.aliases == ["Deepwood"]

    def test_save_load_round_trip_preserves_history_metadata_for_event_result_records(self, tmp_path):
        path = tmp_path / "legacy-history-roundtrip.json"
        sim = Simulator(_make_world(), seed=42)
        sim._record_event(  # noqa: SLF001 - compatibility regression test seam
            EventResult(
                description="A modern event-result path still carries legacy metadata.",
                affected_characters=["char_1", "char_2"],
                stat_changes={"char_1": {"wisdom": 2}},
                event_type="discovery",
                year=sim.world.year,
                metadata={"source": "runtime", "chain": {"step": 1}},
            ),
            location_id="loc_thornwood",
        )
        save_simulation(sim, str(path))

        restored = load_simulation(str(path))

        assert restored is not None
        assert len(restored.world.event_records) == 1
        assert restored.world.event_records[0].primary_actor_id == "char_1"
        assert restored.world.event_records[0].secondary_actor_ids == ["char_2"]


@pytest.mark.parametrize("field,invalid", [
    ("year", True),
    ("summary_key", 3),
    ("secondary_actor_ids", "traveler"),
    ("tags", ["journey", None]),
    ("cause_event_ids", "cause"),
    ("render_params", {"site": {1: "lost"}}),
    ("render_params", {"path": (1, 2)}),
    ("render_params", None),
    ("impacts", [{"delta": {"danger": float("inf")}}]),
])
def test_edited_event_cannot_replace_readable_save(tmp_path, field, invalid):
    path = str(tmp_path / "world.json")
    sim = Simulator(World(), seed=17)
    record = sim.world.record_event(WorldEventRecord(record_id="subject", kind="meeting"))
    assert save_simulation(sim, path)
    previous = (tmp_path / "world.json").read_bytes()
    setattr(record, field, invalid)
    assert not save_simulation(sim, path)
    assert (tmp_path / "world.json").read_bytes() == previous
    restored = load_simulation(path, restore_locale=False)
    assert restored.world.get_event_by_id("subject").kind == "meeting"


def test_event_rechecks_nested_mutations_and_does_not_share_exported_values():
    record = WorldEventRecord(record_id="id", render_params={"sites": ["a"]},
                              impacts=[{"type": "camp", "log": [1]}])
    snapshot = record.to_dict()
    snapshot["impacts"][0]["log"].append(2)
    snapshot["render_params"]["sites"].append("b")
    assert record.impacts[0]["log"] == [1]
    assert record.render_params == {"sites": ["a"]}
    record.impacts[0]["log"].append(float("nan"))
    with pytest.raises(ValueError, match="impacts"):
        record.to_dict()
    with pytest.raises(ValueError, match="impacts"):
        WorldEventRecord.from_dict({"record_id": "id", "impacts": record.impacts})
    record.impacts.clear()
    record.render_params["loop"] = record.render_params
    with pytest.raises(ValueError, match="cyclic"):
        record.to_dict()
    with pytest.raises(ValueError, match="cyclic"):
        WorldEventRecord.from_dict({"record_id": "id", "impacts": [record.render_params]})


def test_event_detaches_nested_input_lists_and_objects_without_coercing_scalars():
    values = [None, 0, False, True, 1, 2.5, "two"]
    metadata = {"log": [{"values": list(values)}]}
    row = WorldEventRecord.from_dict({"record_id": "r", "impacts": [metadata], "render_params": metadata})
    metadata["log"][0]["values"].clear()
    for source in (row.impacts[0], row.render_params):
        copied = source["log"][0]["values"]
        assert copied == values
        assert list(map(type, copied)) == list(map(type, values))
