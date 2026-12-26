"""Tests for the minimal PR-I SettingBundle foundation."""

from __future__ import annotations

import json
import importlib

from fantasy_simulator.content.setting_bundle import (
    CalendarDefinition,
    CalendarMonthDefinition,
    DEFAULT_AETHORIA_BUNDLE_PATH,
    FactionRelationshipDefinition,
    GlossaryEntryDefinition,
    JobDefinition,
    LanguageCommunityDefinition,
    LanguageDefinition,
    LanguageFamilyDefinition,
    LanguageRootRealization,
    NamingRulesDefinition,
    RaceDefinition,
    RouteSeedDefinition,
    SemanticRootDefinition,
    SettingBundle,
    SettingEntryInspection,
    SiteSeedDefinition,
    WorldDefinition,
    build_setting_bundle_authoring_summary,
    bundle_from_dict_validated,
    default_aethoria_bundle,
    load_setting_bundle,
)
from fantasy_simulator.language.schema import SoundChangeRuleDefinition
from fantasy_simulator.world import World


def test_setting_bundle_facade_supports_public_from_import_contract():
    namespace = {}
    expected_names = {
        "CalendarDefinition",
        "CalendarMonthDefinition",
        "DEFAULT_AETHORIA_BUNDLE_PATH",
        "FactionRelationshipDefinition",
        "GlossaryEntryDefinition",
        "JobDefinition",
        "LanguageCommunityDefinition",
        "LanguageDefinition",
        "LanguageFamilyDefinition",
        "LanguageRootRealization",
        "NamingRulesDefinition",
        "RaceDefinition",
        "RouteSeedDefinition",
        "SemanticRootDefinition",
        "SettingBundle",
        "SettingBundleAuthoringSummary",
        "SettingEntryInspection",
        "SiteSeedDefinition",
        "WorldDefinition",
        "build_setting_bundle_authoring_summary",
        "bundle_from_dict_validated",
        "default_aethoria_bundle",
        "default_calendar_definition",
        "legacy_location_id_alias",
        "load_setting_bundle",
        "merge_event_impact_rule_overrides",
        "merge_propagation_rule_overrides",
    }

    exec(
        "from fantasy_simulator.content.setting_bundle import ("
        "CalendarDefinition, CalendarMonthDefinition, DEFAULT_AETHORIA_BUNDLE_PATH, "
        "FactionRelationshipDefinition, GlossaryEntryDefinition, JobDefinition, "
        "LanguageCommunityDefinition, LanguageDefinition, "
        "LanguageFamilyDefinition, LanguageRootRealization, NamingRulesDefinition, "
        "RaceDefinition, RouteSeedDefinition, SemanticRootDefinition, SettingBundle, "
        "SettingBundleAuthoringSummary, SettingEntryInspection, SiteSeedDefinition, WorldDefinition, "
        "build_setting_bundle_authoring_summary, bundle_from_dict_validated, default_aethoria_bundle, "
        "default_calendar_definition, legacy_location_id_alias, load_setting_bundle, "
        "merge_event_impact_rule_overrides, merge_propagation_rule_overrides"
        ")",
        namespace,
    )

    facade = importlib.import_module("fantasy_simulator.content.setting_bundle")
    schema = importlib.import_module("fantasy_simulator.content.setting_bundle_schema")
    calendar_schema = importlib.import_module("fantasy_simulator.content.setting_bundle_schema_calendar")
    core_schema = importlib.import_module("fantasy_simulator.content.setting_bundle_schema_core")
    language_schema = importlib.import_module("fantasy_simulator.content.setting_bundle_schema_language")
    world_schema = importlib.import_module("fantasy_simulator.content.setting_bundle_schema_world")
    inspection = importlib.import_module("fantasy_simulator.content.setting_bundle_inspection")
    loader = importlib.import_module("fantasy_simulator.content.setting_bundle_loader")

    assert namespace["CalendarDefinition"] is schema.CalendarDefinition
    assert namespace["SettingBundle"] is schema.SettingBundle
    assert namespace["WorldDefinition"] is schema.WorldDefinition
    assert namespace["FactionRelationshipDefinition"] is schema.FactionRelationshipDefinition
    assert namespace["LanguageFamilyDefinition"] is schema.LanguageFamilyDefinition
    assert namespace["SemanticRootDefinition"] is schema.SemanticRootDefinition
    assert namespace["LanguageRootRealization"] is schema.LanguageRootRealization
    assert namespace["SettingEntryInspection"] is inspection.SettingEntryInspection
    assert namespace["build_setting_bundle_authoring_summary"] is inspection.build_setting_bundle_authoring_summary
    assert namespace["bundle_from_dict_validated"] is loader.bundle_from_dict_validated
    assert namespace["DEFAULT_AETHORIA_BUNDLE_PATH"] == loader.DEFAULT_AETHORIA_BUNDLE_PATH
    assert set(facade.__all__).issuperset(expected_names)
    calendar_model = importlib.import_module("fantasy_simulator.world_core.calendar")
    assert schema.CalendarDefinition is calendar_schema.CalendarDefinition is calendar_model.CalendarDefinition
    assert schema.CalendarMonthDefinition is calendar_model.CalendarMonthDefinition
    assert schema.RaceDefinition is core_schema.RaceDefinition
    definitions = importlib.import_module("fantasy_simulator.language.definitions")
    assert schema.NamingRulesDefinition is core_schema.NamingRulesDefinition is definitions.NamingRulesDefinition
    assert schema.LanguageDefinition is language_schema.LanguageDefinition is definitions.LanguageDefinition
    assert schema.LanguageCommunityDefinition is definitions.LanguageCommunityDefinition
    assert schema.LanguageRootRealization is definitions.LanguageRootRealization
    assert schema.SemanticRootDefinition is definitions.SemanticRootDefinition
    assert schema.LanguageFamilyDefinition is language_schema.LanguageFamilyDefinition
    assert schema.WorldDefinition is world_schema.WorldDefinition


def test_setting_bundle_public_json_round_trip_uses_facade_exports():
    bundle = SettingBundle(
        schema_version=2,
        world_definition=WorldDefinition(
            world_key="json_contract",
            display_name="JSON Contract Realm",
            lore_text="A compact realm for facade round-trip coverage.",
            calendar=CalendarDefinition(
                calendar_key="compact",
                display_name="Compact Calendar",
                months=[CalendarMonthDefinition("first", "First", 28, season="spring")],
            ),
            races=[RaceDefinition("Human", "Adaptable people.", {"charisma": 1})],
            jobs=[JobDefinition("Scout", "Roadwise watcher.", ["Perception"])],
            factions=["Gate Wardens"],
            site_seeds=[
                SiteSeedDefinition(
                    "loc_gate",
                    "Gate",
                    "A border gate.",
                    "plains",
                    0,
                    0,
                    controlling_faction_id="gate_wardens",
                ),
                SiteSeedDefinition("loc_keep", "Keep", "A hill keep.", "hills", 1, 0),
            ],
            route_seeds=[
                RouteSeedDefinition("route_gate_keep", "loc_gate", "loc_keep", distance=2),
            ],
            naming_rules=NamingRulesDefinition(
                first_names_male=["Aren"],
                first_names_female=["Mira"],
                first_names_non_binary=["Ren"],
                last_names=["Vale"],
            ),
        ),
    )

    payload = json.loads(json.dumps(bundle.to_dict()))
    restored = bundle_from_dict_validated(payload, source="facade json round trip")

    assert restored.to_dict() == bundle.to_dict()


def test_race_definition_round_trips_lifespan_years():
    race = RaceDefinition("Gnome", "Patient makers.", {"intelligence": 2}, lifespan_years=180)

    restored = RaceDefinition.from_dict(race.to_dict())

    assert restored.lifespan_years == 180
    assert restored.to_dict()["lifespan_years"] == 180


def test_default_aethoria_bundle_authors_legacy_race_lifespans():
    lifespans = {
        race.name: race.lifespan_years
        for race in default_aethoria_bundle().world_definition.races
    }

    assert lifespans["Human"] == 80
    assert lifespans["Elf"] == 600
    assert lifespans["Dwarf"] == 250
    assert lifespans["Orc"] == 60


def test_race_definition_rejects_nonpositive_lifespan_from_payload():
    try:
        RaceDefinition.from_dict({"name": "Brief", "description": "", "lifespan_years": 0})
    except ValueError as exc:
        assert "lifespan_years" in str(exc)
    else:
        raise AssertionError("Expected nonpositive race lifespan payload to fail fast")


def test_setting_bundle_validation_rejects_direct_nonpositive_race_lifespan():
    bundle = SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="invalid_lifespan",
            display_name="Invalid Lifespan",
            lore_text="Invalid race lifespan.",
            races=[RaceDefinition("Brief", "", lifespan_years=0)],
            naming_rules=NamingRulesDefinition(last_names=["Fallback"]),
        ),
    )

    try:
        World().setting_bundle = bundle
    except ValueError as exc:
        assert "lifespan_years" in str(exc)
    else:
        raise AssertionError("Expected direct nonpositive race lifespan to fail fast")


def test_world_definition_round_trip():
    world_def = WorldDefinition(
        world_key="custom",
        display_name="Custom Realm",
        lore_text="Custom lore",
        era="Second Dawn",
        cultures=["Skyfolk"],
        factions=["Wardens"],
        civilization_phases=["dawn", "storm", "renewal"],
        world_score_keys=["omens", "cohesion"],
        faction_relationships=[
            FactionRelationshipDefinition(
                faction_a_id="skyfolk",
                faction_b_id="wardens",
                status="tense",
                location_ids=["loc_sky"],
                description="The Skyfolk test the Wardens' border.",
            )
        ],
        languages=[
            LanguageDefinition(
                language_key="proto",
                display_name="Proto",
                family_key="sky_family",
                seed_syllables=["ar", "bel"],
            ),
            LanguageDefinition(
                language_key="child",
                display_name="Child",
                parent_key="proto",
                family_key="sky_family",
                sound_shifts={"b": "v"},
            ),
        ],
        language_families=[
            LanguageFamilyDefinition(
                family_key="sky_family",
                display_name="Sky Family",
                proto_language_key="proto",
            )
        ],
        language_communities=[
            LanguageCommunityDefinition(
                community_key="skyfolk",
                display_name="Skyfolk Speech",
                language_key="child",
                races=["Skyfolk"],
                priority=5,
            )
        ],
        semantic_roots=[
            SemanticRootDefinition(
                root_key="dark",
                meaning_key="dark",
                gloss_en="dark",
                allowed_roles=["modifier"],
            )
        ],
        language_root_realizations=[
            LanguageRootRealization("child", "dark", "kar"),
        ],
    )

    restored = WorldDefinition.from_dict(world_def.to_dict())

    assert restored == world_def


def test_world_definition_defaults_era_runtime_rules_for_legacy_payloads():
    restored = WorldDefinition.from_dict(
        {
            "world_key": "legacy",
            "display_name": "Legacy Realm",
            "lore_text": "Legacy lore",
        }
    )

    assert restored.civilization_phases == ["stable", "crisis", "transition", "new_era", "aftermath"]
    assert restored.world_score_keys == ["prosperity", "safety", "traffic", "mood"]
    assert restored.faction_relationships == []


def test_setting_bundle_round_trip():
    bundle = SettingBundle(
        schema_version=2,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom Realm",
            lore_text="Custom lore",
        ),
    )

    restored = SettingBundle.from_dict(bundle.to_dict())

    assert restored == bundle


def test_world_era_runtime_uses_setting_bundle_rule_vocabulary():
    world = World()
    bundle = world.setting_bundle
    bundle.world_definition.civilization_phases = ["dawn", "storm", "renewal"]
    bundle.world_definition.world_score_keys = ["omens", "cohesion"]
    world.apply_setting_bundle(bundle)

    runtime = world._world_era_runtime()
    assert runtime.civilization_phase == "dawn"
    assert runtime.world_scores == {"omens": 50, "cohesion": 50}

    record = world.apply_civilization_phase_drift(
        "storm",
        score_deltas={"omens": 7},
        month=2,
        day=3,
    )

    assert record is not None
    assert record.render_params["new_civilization_phase"] == "storm"
    assert record.render_params["score_changes"] == [
        {"score_key": "omens", "old_value": 50, "new_value": 57, "delta": 7},
    ]


def test_world_definition_exposes_typed_culture_and_faction_inspection_entries():
    world_def = WorldDefinition(
        world_key="custom",
        display_name="Custom Realm",
        lore_text="Custom lore",
        cultures=["Skyfolk", " River Clans "],
        factions=["Wardens", "Dawn-Court"],
    )

    assert world_def.culture_entries() == [
        SettingEntryInspection("culture", "skyfolk", "Skyfolk"),
        SettingEntryInspection("culture", "river_clans", " River Clans "),
    ]
    assert world_def.faction_entries() == [
        SettingEntryInspection("faction", "wardens", "Wardens"),
        SettingEntryInspection("faction", "dawn_court", "Dawn-Court"),
    ]


def test_world_definition_round_trips_optional_glossary_entries():
    world_def = WorldDefinition(
        world_key="custom",
        display_name="Custom Realm",
        lore_text="Custom lore",
        glossary=[
            GlossaryEntryDefinition(
                term="Star-Road",
                definition="A navigable ley path used by skyfarers.",
                category="cosmology",
            )
        ],
    )

    restored = WorldDefinition.from_dict(world_def.to_dict())

    assert restored == world_def
    assert restored.glossary_entries() == [
        SettingEntryInspection("glossary", "star_road", "Star-Road"),
    ]


def test_setting_bundle_authoring_summary_includes_culture_and_faction_keys():
    bundle = SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom Realm",
            lore_text="Custom lore",
            cultures=["Skyfolk", "River Clans"],
            factions=["Wardens", "Dawn-Court"],
            faction_relationships=[
                FactionRelationshipDefinition("wardens", "dawn_court", status="war"),
                FactionRelationshipDefinition("wardens", "river_clans", status="tense"),
            ],
        ),
    )

    summary = build_setting_bundle_authoring_summary(bundle)

    assert summary.culture_count == 2
    assert summary.faction_count == 2
    assert summary.faction_relationship_count == 2
    assert summary.culture_keys == ["river_clans", "skyfolk"]
    assert summary.faction_keys == ["dawn_court", "wardens"]
    assert summary.faction_relationship_status_counts == {"tense": 1, "war": 1}


def test_setting_bundle_authoring_summary_includes_glossary_keys():
    bundle = SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom Realm",
            lore_text="Custom lore",
            glossary=[
                GlossaryEntryDefinition(term="Star-Road"),
                GlossaryEntryDefinition(term="Ember Crown"),
            ],
        ),
    )

    summary = build_setting_bundle_authoring_summary(bundle)

    assert summary.glossary_count == 2
    assert summary.glossary_keys == ["ember_crown", "star_road"]


def test_setting_bundle_authoring_summary_includes_sites_with_native_names():
    bundle = SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom Realm",
            lore_text="Custom lore",
            languages=[
                LanguageDefinition(
                    language_key="river",
                    display_name="River Speech",
                ),
            ],
            site_seeds=[
                SiteSeedDefinition(
                    location_id="loc_delta",
                    name="Delta",
                    description="",
                    region_type="river",
                    x=1,
                    y=0,
                    language_key="river",
                    native_name="Darun",
                ),
                SiteSeedDefinition(
                    location_id="loc_bluff",
                    name="Bluff",
                    description="",
                    region_type="hill",
                    x=0,
                    y=0,
                    language_key="river",
                    native_name="Brenn",
                ),
                SiteSeedDefinition(
                    location_id="loc_plain",
                    name="Plain",
                    description="",
                    region_type="plain",
                    x=2,
                    y=0,
                    native_name="   ",
                ),
            ],
        ),
    )

    summary = build_setting_bundle_authoring_summary(bundle)

    assert summary.sites_with_native_names == ["loc_bluff", "loc_delta"]


def test_setting_bundle_authoring_summary_reports_site_language_coverage_gaps():
    bundle = SettingBundle(
        schema_version=1,
        world_definition=WorldDefinition(
            world_key="custom",
            display_name="Custom Realm",
            lore_text="Custom lore",
            languages=[
                LanguageDefinition(
                    language_key="river",
                    display_name="River Speech",
                ),
                LanguageDefinition(
                    language_key="hill",
                    display_name="Hill Speech",
                ),
            ],
            site_seeds=[
                SiteSeedDefinition(
                    location_id="loc_delta",
                    name="Delta",
                    description="",
                    region_type="river",
                    x=1,
                    y=0,
                    language_key="river",
                ),
                SiteSeedDefinition(
                    location_id="loc_bluff",
                    name="Bluff",
                    description="",
                    region_type="hill",
                    x=0,
                    y=0,
                    language_key="hill",
                ),
                SiteSeedDefinition(
                    location_id="loc_plain",
                    name="Plain",
                    description="",
                    region_type="plain",
                    x=2,
                    y=0,
                ),
            ],
            language_communities=[
                LanguageCommunityDefinition(
                    community_key="river_folk",
                    display_name="River Folk",
                    language_key="river",
                    regions=["loc_delta"],
                ),
                LanguageCommunityDefinition(
                    community_key="hill_diaspora",
                    display_name="Hill Diaspora",
                    language_key="hill",
                    races=["Human"],
                ),
            ],
        ),
    )

    summary = build_setting_bundle_authoring_summary(bundle)

    assert summary.language_community_count == 2
    assert summary.site_ids_without_language_key == ["loc_plain"]
    assert summary.site_ids_without_language_community == ["loc_bluff", "loc_plain"]
    assert summary.site_ids_without_matching_language_community == ["loc_bluff"]


def test_default_aethoria_bundle_has_minimal_phase_i_slots():
    bundle = default_aethoria_bundle()

    assert bundle.schema_version == 1
    assert bundle.world_definition.world_key == "aethoria"
    assert bundle.world_definition.era == "Age of Embers"
    assert bundle.world_definition.culture_entries()
    assert bundle.world_definition.faction_entries()
    assert {
        (relationship.faction_a_id, relationship.faction_b_id, relationship.status)
        for relationship in bundle.world_definition.faction_relationships
    } >= {
        ("stormwatch_wardens", "silverbrook_merchant_league", "tense"),
        ("aethorian_crown_council", "hearthglow_healers_guild", "allied"),
    }
    assert bundle.world_definition.races
    assert bundle.world_definition.jobs
    assert bundle.world_definition.site_seeds
    assert bundle.world_definition.route_seeds
    assert bundle.world_definition.naming_rules.last_names
    assert bundle.world_definition.languages
    assert bundle.world_definition.language_communities
    assert bundle.world_definition.glossary
    capital_seed = next(
        seed for seed in bundle.world_definition.site_seeds
        if seed.location_id == "loc_aethoria_capital"
    )
    assert "capital" in capital_seed.tags
    assert "default_resident" in capital_seed.tags
    assert {"gate", "market", "notice_board"}.issubset(set(capital_seed.tags))
    assert capital_seed.controlling_faction_id == "aethorian_crown_council"
    tags_by_site_id = {
        seed.location_id: set(seed.tags)
        for seed in bundle.world_definition.site_seeds
    }
    assert {"market", "river"}.issubset(tags_by_site_id["loc_silverbrook"])
    assert "tower" in tags_by_site_id["loc_eastwatch_tower"]
    assert "accident_site" in tags_by_site_id["loc_sunken_ruins"]
    assert {"guild", "inn", "shrine", "library", "barracks", "stable", "arena"}.issubset(
        tags_by_site_id["loc_aethoria_capital"]
    )
    assert {"bridge", "dock", "warehouse", "stable"}.issubset(tags_by_site_id["loc_silverbrook"])
    assert {"forge", "warehouse"}.issubset(tags_by_site_id["loc_ironvein_mine"])
    assert {"farmstead", "mill", "stable"}.issubset(tags_by_site_id["loc_millhaven"])
    assert {"graveyard", "ruined_house"}.issubset(tags_by_site_id["loc_sunken_ruins"])
    assert {"workshop", "library"}.issubset(tags_by_site_id["loc_hearthglow_town"])
    assert {"tower", "barracks", "stable", "watch_camp"}.issubset(tags_by_site_id["loc_sandstone_outpost"])
    controllers_by_site_id = {
        seed.location_id: seed.controlling_faction_id
        for seed in bundle.world_definition.site_seeds
        if seed.controlling_faction_id
    }
    assert controllers_by_site_id.items() >= {
        "loc_aethoria_capital": "aethorian_crown_council",
        "loc_silverbrook": "silverbrook_merchant_league",
        "loc_stormwatch_keep": "stormwatch_wardens",
    }.items()


def test_default_aethoria_world_seeds_initial_location_control():
    world = World()

    assert world.get_location_by_id("loc_aethoria_capital").controlling_faction_id == "aethorian_crown_council"
    assert world.get_location_by_id("loc_silverbrook").controlling_faction_id == "silverbrook_merchant_league"


def test_aethoria_bundle_has_expected_authored_native_names():
    summary = build_setting_bundle_authoring_summary(default_aethoria_bundle())

    assert summary.sites_with_native_names == [
        "loc_aethoria_capital",
        "loc_coral_cove",
        "loc_dawnport",
        "loc_frostpeak_summit",
        "loc_sandstone_outpost",
        "loc_silverbrook",
        "loc_skyveil_monastery",
        "loc_sunken_ruins",
        "loc_thornwood",
    ]


def test_bundle_validation_rejects_route_seed_with_unknown_site() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_route",
            "display_name": "Bad Route",
            "lore_text": "Malformed",
            "site_seeds": [
                {
                    "location_id": "loc_one",
                    "name": "One",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                }
            ],
            "route_seeds": [
                {
                    "route_id": "route_missing",
                    "from_site_id": "loc_one",
                    "to_site_id": "loc_two",
                    "route_type": "road",
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown site seed" in str(exc)
    else:
        raise AssertionError("Expected malformed route seed payload to fail fast")


def test_bundle_validation_preserves_explicitly_empty_route_seeds() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "isolated",
            "display_name": "Isolated",
            "lore_text": "Disconnected",
            "site_seeds": [
                {
                    "location_id": "loc_one",
                    "name": "One",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                },
                {
                    "location_id": "loc_two",
                    "name": "Two",
                    "description": "",
                    "region_type": "village",
                    "x": 1,
                    "y": 0,
                },
            ],
            "route_seeds": [],
        },
    }

    bundle = bundle_from_dict_validated(payload, source="test bundle")

    assert bundle.world_definition.route_seeds == []


def test_aethoria_source_bundle_authors_glossary_and_routes() -> None:
    data = json.loads(DEFAULT_AETHORIA_BUNDLE_PATH.read_text(encoding="utf-8"))
    world_data = data["world_definition"]

    assert len(world_data.get("glossary", [])) >= 6
    assert len(world_data.get("route_seeds", [])) == 40
    assert world_data["route_seeds"][0] == {
        "route_id": "route_001",
        "from_site_id": "loc_frostpeak_summit",
        "to_site_id": "loc_the_grey_pass",
        "route_type": "mountain_pass",
        "distance": 1,
        "blocked": False,
    }


def test_aethoria_source_route_seeds_match_legacy_backfill() -> None:
    data = json.loads(DEFAULT_AETHORIA_BUNDLE_PATH.read_text(encoding="utf-8"))
    authored_routes = data["world_definition"]["route_seeds"]
    legacy_data = json.loads(json.dumps(data))
    legacy_data["world_definition"].pop("route_seeds")

    legacy_bundle = bundle_from_dict_validated(legacy_data, source="legacy aethoria bundle")

    assert authored_routes == [
        route.to_dict() for route in legacy_bundle.world_definition.route_seeds
    ]


def test_bundle_validation_rejects_non_boolean_route_seed_blocked() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_blocked",
            "display_name": "Bad Blocked",
            "lore_text": "Malformed",
            "site_seeds": [
                {
                    "location_id": "loc_one",
                    "name": "One",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                },
                {
                    "location_id": "loc_two",
                    "name": "Two",
                    "description": "",
                    "region_type": "village",
                    "x": 1,
                    "y": 0,
                },
            ],
            "route_seeds": [
                {
                    "route_id": "route_bad",
                    "from_site_id": "loc_one",
                    "to_site_id": "loc_two",
                    "blocked": "false",
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "blocked" in str(exc)
    else:
        raise AssertionError("Expected malformed blocked payload to fail fast")


def test_load_setting_bundle_from_json(tmp_path):
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "world_definition": {
                    "world_key": "archive",
                    "display_name": "Archive",
                    "lore_text": "Stored lore",
                    "era": "Long Quiet",
                    "cultures": ["Archivists"],
                    "factions": ["Keepers"],
                    "races": [
                        {
                            "name": "Archivist",
                            "description": "Careful keepers of memory.",
                            "stat_bonuses": {"intelligence": 3},
                        }
                    ],
                    "jobs": [
                        {
                            "name": "Curator",
                            "description": "Maintains lost knowledge.",
                            "primary_skills": ["Lore Mastery"],
                        }
                    ],
                    "site_seeds": [
                        {
                            "location_id": "loc_archive",
                            "name": "Archive",
                            "description": "A vault of stories.",
                            "region_type": "city",
                            "x": 1,
                            "y": 2,
                        }
                    ],
                    "naming_rules": {
                        "first_names_male": ["Aren"],
                        "first_names_female": ["Lysa"],
                        "first_names_non_binary": ["Quill"],
                        "last_names": ["Shelfkeeper"],
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    bundle = load_setting_bundle(bundle_path)

    assert bundle.schema_version == 3
    assert bundle.world_definition.display_name == "Archive"
    assert bundle.world_definition.cultures == ["Archivists"]
    assert bundle.world_definition.site_seeds[0].location_id == "loc_archive"
    assert bundle.world_definition.naming_rules.last_names == ["Shelfkeeper"]


def test_bundle_validation_rejects_unknown_parent_language():
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "lang",
            "display_name": "Lang",
            "lore_text": "Lang lore",
            "languages": [
                {
                    "language_key": "child",
                    "display_name": "Child",
                    "parent_key": "missing",
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown parent language" in str(exc)
    else:
        raise AssertionError("Expected invalid parent language to fail fast")


def test_bundle_validation_rejects_language_cycles():
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "lang",
            "display_name": "Lang",
            "lore_text": "Lang lore",
            "languages": [
                {
                    "language_key": "a",
                    "display_name": "A",
                    "parent_key": "b",
                },
                {
                    "language_key": "b",
                    "display_name": "B",
                    "parent_key": "a",
                },
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "cyclic language inheritance" in str(exc)
    else:
        raise AssertionError("Expected cyclic language inheritance to fail fast")


def test_bundle_validation_rejects_unknown_language_community_target():
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "lang",
            "display_name": "Lang",
            "lore_text": "Lang lore",
            "languages": [
                {
                    "language_key": "root",
                    "display_name": "Root",
                }
            ],
            "language_communities": [
                {
                    "community_key": "folk",
                    "display_name": "Folk",
                    "language_key": "missing",
                    "races": ["Human"],
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown language community target" in str(exc)
    else:
        raise AssertionError("Expected invalid community target to fail fast")


def test_bundle_validation_rejects_unknown_language_community_race():
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "lang",
            "display_name": "Lang",
            "lore_text": "Lang lore",
            "races": [
                {"name": "Human", "description": "A", "stat_bonuses": {}},
            ],
            "languages": [
                {
                    "language_key": "root",
                    "display_name": "Root",
                }
            ],
            "language_communities": [
                {
                    "community_key": "folk",
                    "display_name": "Folk",
                    "language_key": "root",
                    "races": ["Elff"],
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown community races" in str(exc)
    else:
        raise AssertionError("Expected invalid community race to fail fast")


def test_aethoria_bundle_validation_allows_legacy_community_races_during_catalog_override():
    bundle = default_aethoria_bundle()
    bundle.world_definition.races = []

    restored = bundle_from_dict_validated(bundle.to_dict(), source="test bundle")

    assert restored.world_definition.language_communities


def test_bundle_validation_rejects_unknown_language_community_region():
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "lang",
            "display_name": "Lang",
            "lore_text": "Lang lore",
            "site_seeds": [
                {
                    "location_id": "loc_real",
                    "name": "Real",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                }
            ],
            "languages": [
                {
                    "language_key": "root",
                    "display_name": "Root",
                }
            ],
            "language_communities": [
                {
                    "community_key": "folk",
                    "display_name": "Folk",
                    "language_key": "root",
                    "regions": ["loc_typo"],
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown community regions" in str(exc)
    else:
        raise AssertionError("Expected invalid community region to fail fast")


def test_bundle_validation_rejects_overlapping_consonants_and_vowels():
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "lang",
            "display_name": "Lang",
            "lore_text": "Lang lore",
            "languages": [
                {
                    "language_key": "root",
                    "display_name": "Root",
                    "consonants": ["b", "a"],
                    "vowels": ["a", "e"],
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "overlapping consonants/vowels" in str(exc)
    else:
        raise AssertionError("Expected invalid phonology overlap to fail fast")


def test_world_definition_round_trip_preserves_evolution_interval():
    world_def = WorldDefinition(
        world_key="custom",
        display_name="Custom Realm",
        lore_text="Custom lore",
        languages=[
            LanguageDefinition(
                language_key="root",
                display_name="Root",
                evolution_interval_years=75,
            )
        ],
    )

    restored = WorldDefinition.from_dict(world_def.to_dict())

    assert restored.languages[0].evolution_interval_years == 75


def test_world_definition_round_trip_preserves_structured_sound_change_rules():
    world_def = WorldDefinition(
        world_key="custom",
        display_name="Custom Realm",
        lore_text="Custom lore",
        languages=[
            LanguageDefinition(
                language_key="root",
                display_name="Root",
                inspiration_tags=["germanic_like"],
                sound_change_rules=[
                    SoundChangeRuleDefinition(
                        rule_key="root.lenition",
                        source="t",
                        target="d",
                        before="vowel",
                        after="vowel",
                        position="medial",
                    )
                ],
                evolution_rule_pool=[
                    SoundChangeRuleDefinition(
                        rule_key="root.umlaut",
                        source="a",
                        target="e",
                        after="front_vowel",
                    )
                ],
            )
        ],
    )

    restored = WorldDefinition.from_dict(world_def.to_dict())

    assert restored.languages[0].inspiration_tags == ["germanic_like"]
    assert restored.languages[0].sound_change_rules[0].before == "vowel"
    assert restored.languages[0].evolution_rule_pool[0].rule_key == "root.umlaut"


def test_bundle_validation_rejects_invalid_structured_sound_change_position():
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "lang",
            "display_name": "Lang",
            "lore_text": "Lang lore",
            "languages": [
                {
                    "language_key": "root",
                    "display_name": "Root",
                    "sound_change_rules": [
                        {
                            "rule_key": "bad.rule",
                            "source": "t",
                            "target": "d",
                            "position": "inside",
                        }
                    ],
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "invalid sound change position" in str(exc)
    else:
        raise AssertionError("Expected invalid structured sound change position to fail fast")


def test_load_setting_bundle_reports_missing_required_fields(tmp_path):
    bundle_path = tmp_path / "invalid-bundle.json"
    bundle_path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "missing required field" in str(exc)
    else:
        raise AssertionError("Expected ValueError for missing world_definition")


def test_load_setting_bundle_reports_duplicate_site_seed_ids(tmp_path):
    bundle_path = tmp_path / "invalid-duplicate-sites.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "dup",
                    "display_name": "Dup",
                    "lore_text": "Dup lore",
                    "site_seeds": [
                        {
                            "location_id": "loc_dup",
                            "name": "One",
                            "description": "",
                            "region_type": "city",
                            "x": 0,
                            "y": 0,
                        },
                        {
                            "location_id": "loc_dup",
                            "name": "Two",
                            "description": "",
                            "region_type": "city",
                            "x": 1,
                            "y": 0,
                        },
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "duplicate site seed ids" in str(exc)
        assert "loc_dup" in str(exc)
    else:
        raise AssertionError("Expected ValueError for duplicate site seed ids")


def test_load_setting_bundle_reports_duplicate_site_seed_names(tmp_path):
    bundle_path = tmp_path / "invalid-duplicate-site-names.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "dup",
                    "display_name": "Dup",
                    "lore_text": "Dup lore",
                    "site_seeds": [
                        {
                            "location_id": "loc_dup_one",
                            "name": "Duplicate",
                            "description": "",
                            "region_type": "city",
                            "x": 0,
                            "y": 0,
                        },
                        {
                            "location_id": "loc_dup_two",
                            "name": "Duplicate",
                            "description": "",
                            "region_type": "city",
                            "x": 1,
                            "y": 0,
                        },
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "duplicate site seed names" in str(exc)
        assert "Duplicate" in str(exc)
    else:
        raise AssertionError("Expected ValueError for duplicate site seed names")


def test_bundle_from_dict_rejects_string_tags_instead_of_coercing_characters() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_tags",
            "display_name": "Bad Tags",
            "lore_text": "Malformed",
            "site_seeds": [
                {
                    "location_id": "loc_bad",
                    "name": "Bad",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                    "tags": "capital",
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "tags" in str(exc)
    else:
        raise AssertionError("Expected malformed tags payload to fail fast")


def test_bundle_validation_rejects_negative_site_coordinates() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_coords",
            "display_name": "Bad Coords",
            "lore_text": "Malformed",
            "site_seeds": [
                {
                    "location_id": "loc_bad",
                    "name": "Bad",
                    "description": "",
                    "region_type": "city",
                    "x": -1,
                    "y": 0,
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "negative site seed coordinates" in str(exc)
    else:
        raise AssertionError("Expected negative coordinates to fail fast")


def test_bundle_validation_rejects_unknown_site_controlling_faction() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_controller",
            "display_name": "Bad Controller",
            "lore_text": "Malformed",
            "factions": ["Known Wardens"],
            "site_seeds": [
                {
                    "location_id": "loc_bad",
                    "name": "Bad",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                    "controlling_faction_id": "missing_faction",
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown controlling factions" in str(exc)
        assert "missing_faction" in str(exc)
    else:
        raise AssertionError("Expected unknown site controlling faction to fail fast")


def test_bundle_from_dict_rejects_string_cultures_and_factions() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_lists",
            "display_name": "Bad Lists",
            "lore_text": "Malformed",
            "cultures": "empire",
            "factions": "wardens",
            "site_seeds": [],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "cultures" in str(exc) or "factions" in str(exc)
    else:
        raise AssertionError("Expected malformed cultures/factions payload to fail fast")


def test_bundle_validation_rejects_duplicate_cultures_and_factions() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "duplicate_groups",
            "display_name": "Duplicate Groups",
            "lore_text": "Malformed",
            "cultures": ["Archivists", "Archivists"],
            "factions": ["Keepers"],
            "site_seeds": [],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "duplicate culture names" in str(exc)
    else:
        raise AssertionError("Expected duplicate cultures to fail fast")

    payload["world_definition"]["cultures"] = ["Archivists"]
    payload["world_definition"]["factions"] = ["Keepers", "Keepers"]

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "duplicate faction names" in str(exc)
    else:
        raise AssertionError("Expected duplicate factions to fail fast")


def test_bundle_validation_rejects_duplicate_culture_and_faction_inspection_keys() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "duplicate_group_keys",
            "display_name": "Duplicate Group Keys",
            "lore_text": "Malformed",
            "cultures": ["Dawn-Court", "Dawn Court"],
            "factions": ["Keepers"],
            "site_seeds": [],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "duplicate culture inspection keys" in str(exc)
    else:
        raise AssertionError("Expected duplicate culture keys to fail fast")

    payload["world_definition"]["cultures"] = ["Archivists"]
    payload["world_definition"]["factions"] = ["Dawn-Court", "Dawn Court"]

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "duplicate faction inspection keys" in str(exc)
    else:
        raise AssertionError("Expected duplicate faction keys to fail fast")


def test_bundle_validation_rejects_blank_cultures_and_factions() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "blank_groups",
            "display_name": "Blank Groups",
            "lore_text": "Malformed",
            "cultures": [""],
            "factions": ["Keepers"],
            "site_seeds": [],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "blank culture names" in str(exc)
    else:
        raise AssertionError("Expected blank cultures to fail fast")

    payload["world_definition"]["cultures"] = ["Archivists"]
    payload["world_definition"]["factions"] = ["  "]

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "blank faction names" in str(exc)
    else:
        raise AssertionError("Expected blank factions to fail fast")


def test_bundle_validation_rejects_invalid_era_runtime_rule_lists() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "rules",
            "display_name": "Rules",
            "lore_text": "Rules lore",
            "civilization_phases": ["dawn", "dawn"],
            "world_score_keys": ["omens"],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "duplicate civilization_phases" in str(exc)
    else:
        raise AssertionError("Expected duplicate civilization phases to fail fast")

    payload["world_definition"]["civilization_phases"] = ["dawn"]
    payload["world_definition"]["world_score_keys"] = ["  "]
    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "blank world_score_keys" in str(exc)
    else:
        raise AssertionError("Expected blank world score keys to fail fast")


def test_bundle_validation_rejects_invalid_faction_relationships() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "politics",
            "display_name": "Politics",
            "lore_text": "Politics lore",
            "factions": ["Wardens", "Dawn Court"],
            "site_seeds": [
                {
                    "location_id": "loc_gate",
                    "name": "Gate",
                    "description": "A border gate.",
                    "region_type": "city",
                    "x": 1,
                    "y": 1,
                }
            ],
            "faction_relationships": [
                {
                    "faction_a_id": "wardens",
                    "faction_b_id": "dawn_court",
                    "status": "war",
                    "location_ids": ["loc_gate"],
                }
            ],
        },
    }

    bundle = bundle_from_dict_validated(payload, source="test bundle")
    assert bundle.world_definition.faction_relationships[0].status == "war"

    payload["world_definition"]["faction_relationships"][0]["status"] = "feuding"
    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown faction relationship status" in str(exc)
    else:
        raise AssertionError("Expected unknown faction relationship status to fail fast")

    payload["world_definition"]["faction_relationships"][0]["status"] = "war"
    payload["world_definition"]["faction_relationships"][0]["location_ids"] = ["loc_missing"]
    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown site ids" in str(exc)
    else:
        raise AssertionError("Expected unknown relationship site id to fail fast")


def test_bundle_validation_rejects_blank_glossary_terms() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "blank_glossary",
            "display_name": "Blank Glossary",
            "lore_text": "Malformed",
            "glossary": [
                {
                    "term": "  ",
                    "definition": "Whitespace is not a term.",
                }
            ],
            "site_seeds": [],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "blank glossary terms" in str(exc)
    else:
        raise AssertionError("Expected blank glossary terms to fail fast")


def test_bundle_validation_rejects_duplicate_glossary_terms_and_keys() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "duplicate_glossary",
            "display_name": "Duplicate Glossary",
            "lore_text": "Malformed",
            "glossary": [
                {"term": "Star Road", "definition": "First."},
                {"term": "Star Road", "definition": "Second."},
            ],
            "site_seeds": [],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "duplicate glossary terms" in str(exc)
        assert "Star Road" in str(exc)
    else:
        raise AssertionError("Expected duplicate glossary terms to fail fast")

    payload["world_definition"]["glossary"] = [
        {"term": "Star-Road", "definition": "First."},
        {"term": "Star Road", "definition": "Second."},
    ]

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "duplicate glossary inspection keys" in str(exc)
        assert "star_road" in str(exc)
    else:
        raise AssertionError("Expected duplicate glossary keys to fail fast")


def test_load_setting_bundle_reports_duplicate_race_names(tmp_path):
    bundle_path = tmp_path / "invalid-duplicate-races.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "dup",
                    "display_name": "Dup",
                    "lore_text": "Dup lore",
                    "races": [
                        {"name": "Mirrorkin", "description": "A", "stat_bonuses": {}},
                        {"name": "Mirrorkin", "description": "B", "stat_bonuses": {}},
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "duplicate race names" in str(exc)
        assert "Mirrorkin" in str(exc)
    else:
        raise AssertionError("Expected ValueError for duplicate race names")


def test_load_setting_bundle_reports_duplicate_job_names(tmp_path):
    bundle_path = tmp_path / "invalid-duplicate-jobs.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "dup",
                    "display_name": "Dup",
                    "lore_text": "Dup lore",
                    "jobs": [
                        {"name": "Binder", "description": "A", "primary_skills": []},
                        {"name": "Binder", "description": "B", "primary_skills": []},
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "duplicate job names" in str(exc)
        assert "Binder" in str(exc)
    else:
        raise AssertionError("Expected ValueError for duplicate job names")


def test_load_setting_bundle_reports_ambiguous_legacy_location_aliases(tmp_path):
    bundle_path = tmp_path / "invalid-legacy-alias-collision.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "dup",
                    "display_name": "Dup",
                    "lore_text": "Dup lore",
                    "site_seeds": [
                        {
                            "location_id": "loc_alpha_one",
                            "name": "Alpha-One",
                            "description": "",
                            "region_type": "city",
                            "x": 0,
                            "y": 0,
                        },
                        {
                            "location_id": "loc_alpha_two",
                            "name": "Alpha One",
                            "description": "",
                            "region_type": "city",
                            "x": 1,
                            "y": 0,
                        },
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "ambiguous legacy location id aliases" in str(exc)
    else:
        raise AssertionError("Expected ValueError for ambiguous legacy aliases")


def test_load_setting_bundle_requires_gendered_name_pools(tmp_path):
    bundle_path = tmp_path / "invalid-naming.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "naming",
                    "display_name": "Naming",
                    "lore_text": "Naming lore",
                    "naming_rules": {
                        "first_names_non_binary": ["Quill"],
                        "last_names": ["Ink"],
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "first_names_male" in str(exc)
    else:
        raise AssertionError("Expected ValueError for incomplete naming rules")


def test_empty_calendar_definition_uses_consistent_30_day_fallback():
    calendar = CalendarDefinition(
        calendar_key="empty",
        display_name="Empty",
        months=[],
    )

    assert calendar.months_per_year == 1
    assert calendar.days_in_month(1) == 30
    assert calendar.days_per_year == 30


def test_bundle_authoring_summary_exposes_region_route_and_language_breakdowns():
    bundle = default_aethoria_bundle()

    summary = build_setting_bundle_authoring_summary(bundle)

    assert summary.world_key == "aethoria"
    assert summary.site_count == len(bundle.world_definition.site_seeds)
    assert summary.route_count == len(bundle.world_definition.route_seeds)
    assert "loc_aethoria_capital" in summary.capital_site_ids
    assert "loc_aethoria_capital" in summary.resident_site_ids
    assert summary.culture_count == len(bundle.world_definition.cultures)
    assert summary.faction_count == len(bundle.world_definition.factions)
    assert summary.faction_relationship_count == len(bundle.world_definition.faction_relationships)
    assert summary.glossary_count == len(bundle.world_definition.glossary)
    assert summary.language_family_count == len(bundle.world_definition.language_families)
    assert "aethic_heartlanders" in summary.culture_keys
    assert "aethorian_crown_council" in summary.faction_keys
    assert summary.faction_relationship_status_counts["tense"] >= 1
    assert "arcane_cataclysm" in summary.glossary_keys
    assert "ley_lines" in summary.glossary_keys
    assert summary.site_counts_by_region_type["city"] >= 1
    assert summary.route_counts_by_type["road"] >= 1
    assert "aethic_common" in summary.language_keys
    assert "aethic_family" in summary.language_family_keys
    assert summary.language_keys_without_family == []
    assert summary.semantic_root_count >= 9
    assert summary.language_root_realization_count >= 45
    assert summary.root_realization_coverage_by_language["aethic_common"] >= 9
    assert "loc_thornwood" in summary.community_keys_by_region
    assert summary.language_community_count == len(bundle.world_definition.language_communities)
    assert summary.site_ids_without_language_key == []
    assert summary.site_ids_without_language_community == []
    assert summary.site_ids_without_matching_language_community == []


def test_aethoria_bundle_authoring_coverage_has_language_for_each_site():
    bundle = default_aethoria_bundle()
    world = bundle.world_definition
    language_keys = {language.language_key for language in world.languages}
    community_regions = {
        region_id
        for community in world.language_communities
        for region_id in community.regions
    }

    for seed in world.site_seeds:
        assert seed.language_key in language_keys
        assert seed.location_id in community_regions


def test_bundle_validation_rejects_native_name_without_language_key() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_native_name",
            "display_name": "Bad Native Name",
            "lore_text": "Malformed",
            "site_seeds": [
                {
                    "location_id": "loc_bad",
                    "name": "Bad",
                    "native_name": "Baad",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "native_name" in str(exc)
        assert "language_key" in str(exc)
    else:
        raise AssertionError("Expected native_name without language_key to fail fast")


def test_bundle_validation_treats_blank_native_name_as_absent() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "blank_native_name",
            "display_name": "Blank Native Name",
            "lore_text": "Sparse but valid",
            "site_seeds": [
                {
                    "location_id": "loc_blank",
                    "name": "Blank",
                    "native_name": "   ",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                }
            ],
        },
    }

    bundle = bundle_from_dict_validated(payload, source="test bundle")

    assert bundle.world_definition.site_seeds[0].native_name == "   "


def test_bundle_validation_rejects_unknown_language_root_realization_reference() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_root_realization",
            "display_name": "Bad Root Realization",
            "lore_text": "Malformed",
            "languages": [
                {"language_key": "root", "display_name": "Root"},
            ],
            "semantic_roots": [
                {"root_key": "dark", "meaning_key": "dark", "gloss_en": "dark"},
            ],
            "language_root_realizations": [
                {"language_key": "root", "root_key": "missing", "surface": "kar"},
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown semantic root" in str(exc)
    else:
        raise AssertionError("Expected unknown semantic root realization to fail fast")


def test_bundle_validation_rejects_unknown_language_family_reference() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_language_family",
            "display_name": "Bad Language Family",
            "lore_text": "Malformed",
            "languages": [
                {
                    "language_key": "root",
                    "display_name": "Root",
                    "family_key": "missing_family",
                },
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "unknown language family" in str(exc)
    else:
        raise AssertionError("Expected unknown language family reference to fail fast")


def test_bundle_validation_rejects_non_positive_route_distance() -> None:
    payload = {
        "schema_version": 1,
        "world_definition": {
            "world_key": "bad_distance",
            "display_name": "Bad Distance",
            "lore_text": "Malformed",
            "site_seeds": [
                {
                    "location_id": "loc_one",
                    "name": "One",
                    "description": "",
                    "region_type": "city",
                    "x": 0,
                    "y": 0,
                },
                {
                    "location_id": "loc_two",
                    "name": "Two",
                    "description": "",
                    "region_type": "village",
                    "x": 1,
                    "y": 0,
                },
            ],
            "route_seeds": [
                {
                    "route_id": "route_bad",
                    "from_site_id": "loc_one",
                    "to_site_id": "loc_two",
                    "distance": 0,
                }
            ],
        },
    }

    try:
        bundle_from_dict_validated(payload, source="test bundle")
    except ValueError as exc:
        assert "distance >= 1" in str(exc)
    else:
        raise AssertionError("Expected non-positive route distance to fail fast")


def test_load_setting_bundle_rejects_invalid_event_impact_rule_delta(tmp_path):
    bundle_path = tmp_path / "invalid-impact-rules.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "invalid",
                    "display_name": "Invalid",
                    "lore_text": "Invalid lore",
                    "event_impact_rules": {
                        "meeting": {
                            "mood": "loud",
                        }
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "event_impact_rules" in str(exc)
        assert "Unsupported impact delta type" in str(exc)
    else:
        raise AssertionError("Expected ValueError for invalid impact rule delta")


def test_load_setting_bundle_rejects_unknown_event_impact_attribute(tmp_path):
    bundle_path = tmp_path / "unknown-impact-attribute.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "invalid",
                    "display_name": "Invalid",
                    "lore_text": "Invalid lore",
                    "event_impact_rules": {
                        "meeting": {
                            "curiosity": 3,
                        }
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "event_impact_rules" in str(exc)
        assert "Unsupported impact attribute" in str(exc)
    else:
        raise AssertionError("Expected ValueError for unknown impact attribute")


def test_load_setting_bundle_rejects_unknown_propagation_section(tmp_path):
    bundle_path = tmp_path / "unknown-propagation-section.json"
    bundle_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "world_definition": {
                    "world_key": "invalid",
                    "display_name": "Invalid",
                    "lore_text": "Invalid lore",
                    "propagation_rules": {
                        "omens": {
                            "decay": 1,
                        }
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        load_setting_bundle(bundle_path)
    except ValueError as exc:
        assert "propagation_rules" in str(exc)
        assert "Unsupported propagation section" in str(exc)
    else:
        raise AssertionError("Expected ValueError for unknown propagation section")


def test_world_apply_setting_bundle_rejects_invalid_propagation_rule_override():
    world = World()
    bundle = world.setting_bundle
    bundle.world_definition.propagation_rules = {
        "danger": {
            "decay": "fast",
        }
    }

    try:
        world.apply_setting_bundle(bundle)
    except ValueError as exc:
        assert "propagation_rules" in str(exc)
        assert "must be numeric" in str(exc)
    else:
        raise AssertionError("Expected ValueError for invalid propagation rule override")


def test_world_apply_setting_bundle_rejects_unknown_propagation_rule_key():
    world = World()
    bundle = world.setting_bundle
    bundle.world_definition.propagation_rules = {
        "danger": {
            "mystery": 4,
        }
    }

    try:
        world.apply_setting_bundle(bundle)
    except ValueError as exc:
        assert "propagation_rules" in str(exc)
        assert "Unsupported propagation key" in str(exc)
    else:
        raise AssertionError("Expected ValueError for unknown propagation rule key")
