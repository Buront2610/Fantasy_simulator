"""Golden fixtures from d8a931f, and attested rather than redrawn place names."""

from __future__ import annotations

import hashlib
import json

from fantasy_simulator.language.state import LanguageEvolutionRecord
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord


# Digests cover all 18 entries of each of four ordered pools, not just the examples.
_PERSONAL_POOLS = {
    "elder_speech": ("Eler", "Elthalas", "d23748b46923491e2c648a40f12109e7d892d30c9b5024c0a620688bcbd20b1b"),
    "proto_quenic": ("Varion", "Quelondor", "4ab6bf886a9c00c9b7ec44e1770cd3d2237aa5df949d1d4a9802c702eeba54f4"),
    "quenic": ("Lumion", "Celsernor", "d14cba8a31e8540de3a32fbde54e60ca8495b44a24b8ea64a3bb78bc38b11b5d"),
    "sindral": ("Gwynaelon", "Gwynibryn", "bc8701aa1ff6c957ac44d9b44f99b4b80c67dc507534773ef0e88af3f54973d3"),
    "proto_aethic": ("Calbaran", "Marmere", "7ce855002638ec2a56a6d4ba8578857c2e6abe82a49343ec3ba80bbbbef25fa1"),
    "aethic_common": ("Ashoric", "Corashstone", "96a80c53acca95d6cf12320db34bb6069706d51cfc240fe1a05e582ac8eab3f0"),
    "khazic": ("Kazin", "Thorgriforge", "39cc109a3627c78f70cf80e839efba36054e1c1de67045f3a1d0cd4a24e8338f"),
    "orcish_steppe": ("Gorurak", "Mokufang", "73110e6a5917e1bb4ae9684f8f5b69b0ff7f6707aee63fb79a9b514cbba8eaf3"),
}
_ENDONYMS = {
    "loc_frostpeak_summit": "Kazdrum",
    "loc_the_grey_pass": "Barkazdrum",
    "loc_skyveil_monastery": "Lumenor",
    "loc_ironvein_mine": "Thorkazdum",
    "loc_stormwatch_keep": "Ashvalford",
    "loc_thornwood": "Thelbryn",
    "loc_ashenvale": "Gwynathal",
    "loc_silverbrook": "Silvermere",
    "loc_goblin_warrens": "Urkrazug",
    "loc_eastwatch_tower": "Ashuford",
    "loc_elderroot_forest": "Lumadhel",
    "loc_millhaven": "Ashomere",
    "loc_aethoria_capital": "Aethorstead",
    "loc_sunken_ruins": "Sairiel",
    "loc_saltmarsh": "Ashmere",
    "loc_dragonbone_ridge": "Saindor",
    "loc_dusty_crossroads": "Elmashmere",
    "loc_hearthglow_town": "Brynuwick",
    "loc_mirefen_swamp": "Zugar",
    "loc_dawnport": "Dawnwick",
    "loc_sunbaked_plains": "Kragzug",
    "loc_sandstone_outpost": "Kraggar",
    "loc_the_verdant_vale": "Branthethal",
    "loc_obsidian_crater": "Varindor",
    "loc_coral_cove": "Celdhel",
}


def test_default_personal_names_and_all_endonyms_are_stable() -> None:
    world = World()
    assert {site.id: site.generated_endonym for site in world.grid.values()} == _ENDONYMS
    for key, (given, surname, checksum) in _PERSONAL_POOLS.items():
        rules = world.language_engine.profile(key).naming_rules
        assert (rules.first_names_male[0], rules.last_names[0]) == (given, surname)
        pool = [rules.first_names_male, rules.first_names_female, rules.first_names_non_binary, rules.last_names]
        assert hashlib.sha256(json.dumps(pool, separators=(",", ":")).encode()).hexdigest() == checksum


def test_intervocalic_change_and_added_candidate_do_not_redraw_the_grey_pass() -> None:
    world = World()
    engine = world.language_engine
    history = list(world.location_name_history)
    initial = engine.trace_toponym("khazic", seed_key="loc_the_grey_pass", region_type="mountain")
    assert (initial.surface, initial.chunks) == ("Barkazdrum", ["bar", "kaz", "drum"])
    record = WorldEventRecord(
        year=1000, kind="natural_faction_conflict", record_id="evt_conflict", location_id="loc_the_grey_pass",
    )
    evolution = world.apply_language_evolution_from_event(record)
    assert evolution is not None
    assert (evolution.source_token, evolution.target_token) == ("k", "g")
    assert evolution.rule_before == evolution.rule_after == "vowel"
    assert evolution.added_toponym_suffix == "var"
    assert world.language_engine is engine
    assert engine.trace_toponym("khazic", seed_key="loc_the_grey_pass", region_type="mountain") == initial
    assert world.location_endonym("loc_the_grey_pass") == "Barkazdrum"
    assert world.location_endonym("loc_ironvein_mine") == "Thorkazdum"
    assert world.location_name_history == history


def test_existing_surface_receives_only_the_new_rule_and_the_event_is_recorded_once(monkeypatch) -> None:
    world = World()
    site = world.get_location_by_id("loc_the_grey_pass")
    assert site is not None
    # A legacy surface is not required to be reproducible from the new pool.
    site.generated_endonym = "Bakak"
    site.aliases = ["First crossing", "Bakak", "Bagak"]
    assert world.location_endonym(site.id) == "Bakak"
    change = LanguageEvolutionRecord(
        1031, "khazic", "k", "g", rule_key="test.contact", rule_before="vowel", rule_after="vowel",
    )
    monkeypatch.setattr(world.language_engine, "derive_evolution_record", lambda *args, **kwargs: change)
    event = WorldEventRecord(year=1031, kind="route_reopened", record_id="evt_reopen", location_id=site.id)
    assert world.apply_language_evolution_from_event(event) is not None
    assert world.apply_language_evolution_from_event(event) is None
    assert world.location_endonym(site.id) == "Bagak"
    assert site.aliases == ["First crossing"]
    entries = [item for item in world.location_name_history if item.source_event_id == "evt_reopen"]
    assert len(entries) == 1
    entry = entries[0]
    assert (entry.previous_surface, entry.surface, entry.year) == ("Bakak", "Bagak", 1031)
    assert world.location_endonym("loc_frostpeak_summit") == "Kazdrum"


def test_evolved_traces_keep_the_original_components_and_native_names_are_fixed(monkeypatch) -> None:
    world = World()
    engine = world.language_engine
    key, site_id = "khazic", "loc_the_grey_pass"
    before = engine.trace_toponym(key, seed_key=site_id, region_type="mountain")
    change = LanguageEvolutionRecord(1000, key, "k", "g", rule_key="test.shift", added_toponym_suffix="var")
    monkeypatch.setattr(engine, "derive_evolution_record", lambda *args, **kwargs: change)
    event = WorldEventRecord(year=1000, kind="route_reopened", record_id="evt_shift", location_id=site_id)
    assert world.apply_language_evolution_from_event(event) is not None
    after = engine.trace_toponym(key, seed_key=site_id, region_type="mountain")
    assert after.surface == "Bargazdrum" == world.location_endonym(site_id)
    assert after.chunks == before.chunks
    assert world.location_endonym("loc_frostpeak_summit") == "Kazdrum"
    assert engine.generate_toponym(key, seed_key=site_id, region_type="mountain") == after.surface
    restored = World.from_dict(world.to_dict())
    assert restored.location_endonym(site_id) == "Bargazdrum"
    assert restored.location_name_history == world.location_name_history


def test_reading_status_does_not_add_empty_states_to_a_later_snapshot() -> None:
    world = World()
    world.language_status()
    assert world.language_engine.runtime_states_snapshot() == {}
    change = LanguageEvolutionRecord(1000, "khazic", "k", "g", rule_key="test.shift")
    assert world._apply_language_evolution_record(change)
    assert set(world.to_dict()["language_runtime_states"]) == {"khazic"}
