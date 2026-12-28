"""Originals must survive a change of ruler, language, name, locale and century."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.i18n import use_locale
from fantasy_simulator.language.state import LanguageEvolutionRecord
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_history.retention import compact_world_history


def _battle(world, **options):
    return world.record_event(WorldEventRecord(
        kind="war_battle", year=world.year, location_id="loc_sunken_ruins", description="Ignore this unreliable tale",
        render_params={"winner_faction_id": "thornwood_circle", "loser_faction_id": "ironvein_delvers_compact"},
        **options,
    ))


def test_the_same_battle_has_opposite_perspectives_and_an_independent_witness():
    world = campaign_world()
    battle = _battle(world)
    winner, loser, local = battle.tablets
    assert winner.language_key == "sindral" and winner.frame_key == "annals_victory"
    assert loser.language_key == "khazic" and loser.frame_key == "annals_loss"
    assert local.language_key == "proto_quenic" and local.site_id == battle.location_id
    assert len({t.culture_key for t in battle.tablets}) == len({t.surface for t in battle.tablets}) == 3
    assert dict(winner.names)["first"] == dict(loser.names)["second"]
    assert dict(winner.names)["second"] == dict(loser.names)["first"]
    grammar = scribal_grammar(world)
    assert "defeated" in read_text(grammar, winner, world.year).translation("en")
    assert "敗れた" in read_text(grammar, loser, world.year).translation("ja")
    assert "clashed" in read_text(grammar, local, world.year).translation("en")
    assert all("Ignore" not in t.surface and "faction_id" not in t.surface for t in battle.tablets)
    assert not _battle(world, visibility="private").tablets
    assert not _battle(World()).tablets  # no culture rules in the legacy default
    assert not world.record_event(WorldEventRecord(kind="war_battle", year=world.year)).tablets


def test_two_families_and_the_town_keep_distinct_versions_of_a_rescue():
    sim = new_crossroads()
    world = sim.world
    a, b = (world.get_character_by_id(key) for key in ("tess", "ivo"))
    record = world.record_event(WorldEventRecord(
        kind="adventure_rescued", year=world.year, location_id="loc_stormwatch_keep",
        primary_actor_id=a.char_id, secondary_actor_ids=[b.char_id],
        render_params={"name": a.name, "target": b.name, "target_id": b.char_id},
    ))
    assert a.race == b.race
    assert [t.language_key for t in record.tablets] == ["sindral", "khazic", "aethic_common"]
    assert dict(record.tablets[1].names)["first"] == b.name
    assert dict(record.tablets[1].names)["second"] == a.name
    assert record.tablets[1].frame_key == "annals_survival"
    assert not world.record_event(replace(record, record_id="ambiguous", render_params={"target_id": "other"},
                                          tablets=())).tablets
    a.name = "Later alias"
    world.year += 400
    world.MAX_EVENT_RECORDS = 2
    for i in range(8):
        world.record_event(WorldEventRecord(kind="generic", year=world.year, record_id=str(i)))
    compact_world_history(world, max_event_records=1, recent_years=0)
    restored = World.from_dict(world.to_dict()).get_event_by_id(record.record_id)
    assert restored.tablets == record.tablets
    assert "Later alias" not in restored.tablets[0].surface


def test_no_rewriting_an_old_sentence_even_in_the_year_of_a_sound_change():
    sim = new_crossroads()
    world = sim.world
    event = world.get_events_by_kind("route_blocked")[0]
    item = event.tablets[0]
    change = LanguageEvolutionRecord(world.year, "khazic", "z", "t")
    world._apply_language_evolution_record(change)
    world.language_evolution_history.append(change)
    restored = Simulator.from_dict(sim.to_dict()).world
    grammar = scribal_grammar(restored)
    original = read_text(grammar, item, event.year)
    assert item.surface == original.surface != read_text(grammar, item, restored.year, modern=True).surface
    with use_locale("en"):
        assert "closed" in original.translation("en")
        assert "閉ざされた" in original.translation("ja")
    assert restored.get_event_by_id(event.record_id).tablets == event.tablets
    bundle = restored.setting_bundle
    bundle.world_definition.culture_rules = []
    with pytest.raises(ValueError):
        restored.apply_setting_bundle(bundle)
    assert Simulator.from_dict(sim.to_dict()).world.to_dict() == restored.to_dict()


def test_no_retroactive_tablets_and_no_cross_wiring_at_either_persistence_boundary():
    world = campaign_world()
    source = _battle(world)
    data = world.to_dict()
    original = data["event_records"][0]
    for key, wrong in (
        ("language_key", "khazic"), ("surface", "changed"), ("culture_key", "other"),
        ("stage_id", "g1:999:future"), ("names", {}), ("frame_key", "unknown"), ("place_name", "Later name"),
    ):
        bad = deepcopy(data)
        bad["event_records"][0]["tablets"][0][key] = wrong
        with pytest.raises(ValueError):
            World.from_dict(bad)
    with pytest.raises(ValueError, match="Duplicate tablet"):
        WorldEventRecord.from_dict({**original, "tablets": original["tablets"] * 2})
    with pytest.raises(ValueError):
        WorldEventRecord.from_dict({**original, "tablets": {}})
    source.render_params["winner_faction_id"] = "another_house"
    with pytest.raises(ValueError, match="tablet"):
        world.to_dict()
    del original["tablets"]
    old = World.from_dict(data)
    assert not old.event_records[0].tablets
    assert "tablets" not in old.to_dict()["event_records"][0]
    assert _battle(old).tablets
