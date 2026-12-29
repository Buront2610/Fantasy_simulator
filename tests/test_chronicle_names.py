"""Use the scribe's alphabet for names and the historical bindings for interpretation."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.i18n import use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord


def _rescue(world, first=None, second=None):
    return world.record_event(WorldEventRecord(
        record_id="rescue-names", kind="adventure_rescued", year=world.year, location_id="loc_stormwatch_keep",
        primary_actor_id="tess", secondary_actor_ids=["ivo"],
        render_params={"name": first or world.get_character_by_id("tess").name,
                       "target": second or world.get_character_by_id("ivo").name, "target_id": "ivo"},
    ))


def test_earlier_kana_spellings_remain_readable_after_a_scenario_adopts_those_names():
    sim = new_crossroads()
    event = _rescue(sim.world, "ルイン", "ローワン")
    data = sim.to_dict()
    raw = next(e for e in data["world"]["event_records"] if e["record_id"] == event.record_id)
    for row in raw["tablets"]:
        row["surface"] = row["surface"].replace("Luin", "Ruin").replace("Rowan", "Roowan")
    restored = Simulator.from_dict(data)
    assert restored.world.get_event_by_id(event.record_id).tablets == event.tablets
    raw["tablets"][0]["surface"] += "!"
    with pytest.raises(ValueError):
        Simulator.from_dict(data)


def test_scribes_use_the_same_names_in_either_ui_and_keep_the_japanese_reading():
    with use_locale("ja"):
        world = new_crossroads().world
        event = _rescue(world)
    with use_locale("en"):
        english = _rescue(new_crossroads().world)
    assert [t.surface for t in event.tablets] == [t.surface for t in english.tablets]
    assert event.tablets[0].surface == "mad es Ivo Ashvalford esnim Tess"
    grammar = scribal_grammar(world)
    for tablet in event.tablets:
        for modern in (False, True):
            text = read_text(grammar, tablet, event.year, modern=modern)
            assert text.surface.isascii() and "Tess" in text.surface and "Ivo" in text.surface
            assert text.lines("ja")[1].isascii()
            assert "テス" in text.translation("ja") and "イヴォ" in text.translation("ja")
            names = {t.surface: t.underlying for t in text.tokens if t.root_keys == ("name",)}
            assert names["Tess"] == ("テス",) and names["Ivo"] == ("イヴォ",)
            assert "イヴォ" in text.lines("ja")[2]


def test_kana_and_custom_names_stay_legible_with_the_spelling_and_gloss_separate():
    world = new_crossroads().world
    a, b = "ミラ・シェリー", "ゆうき"
    event = _rescue(world, a, b)
    for tablet in event.tablets:
        assert "Mira Sherii" in tablet.surface and "Yuuki" in tablet.surface
        text = read_text(scribal_grammar(world), tablet, world.year)
        assert a in text.translation("ja") and b in text.translation("ja")
    assert World.from_dict(world.to_dict()).get_event_by_id(event.record_id).tablets == event.tablets


def test_renamed_site_keeps_a_local_spelling_for_an_unreadable_name_and_preserves_both_glosses():
    world = campaign_world(2, 1)
    event = world.record_event(WorldEventRecord(
        kind="location_renamed", year=world.year, location_id="loc_thornwood",
        render_params={"old_name": "月の森", "new_name": "ｱｶﾂｷ"},
    ))
    tablet, = event.tablets
    assert "Akatsuki" in tablet.surface and tablet.surface.isascii()
    text = read_text(scribal_grammar(world), tablet, event.year)
    old, = (token for token in text.tokens if token.underlying == ("月の森",))
    assert old.surface.isalpha() and old.surface != "Akatsuki"
    assert text.translation("ja") == "月の森はｱｶﾂｷと名を改めた。"
    loaded = World.from_dict(world.to_dict())
    assert loaded.get_event_by_id(event.record_id).tablets == (tablet,)
    assert read_text(scribal_grammar(loaded), tablet, world.year + 300, modern=True).surface == tablet.surface


def test_old_save_recovered_only_after_checking_the_original_names_and_seal():
    with use_locale("ja"):
        world = new_crossroads().world
        event = _rescue(world)
    payload = world.to_dict()
    raw = next(e for e in payload["event_records"] if e["record_id"] == event.record_id)
    # Literal first witness saved by the previous release (753d69f), mixed with current witnesses.
    raw["tablets"][0].update(surface="mad es イヴォ Ashvalford esnim テス", seal="81e4cba8844485caef0caac6")
    original = deepcopy(payload)
    with use_locale("en"):
        restored = World.from_dict(payload)
    assert original == payload
    assert event.tablets[0].seal == "81e4cba8844485caef0caac6"  # References in older field notes still resolve.
    assert restored.get_event_by_id(event.record_id).tablets == event.tablets
    key = Key(event.record_id, event.tablets[0].site_id)
    tablet = Archive.current(restored).originals[key].tablet
    assert tablet.surface == "mad es Ivo Ashvalford esnim Tess"
    assert World.from_dict(restored.to_dict()).to_dict() == restored.to_dict()
    for field, value in (("surface", "mad es テス Ashvalford esnim イヴォ"), ("seal", "0" * 24)):
        bad = deepcopy(original)
        row = next(e for e in bad["event_records"] if e["record_id"] == event.record_id)
        row["tablets"][0][field] = value
        with pytest.raises(ValueError, match="Invalid tablet"):
            World.from_dict(bad)
    event.tablets = (replace(tablet, surface=raw["tablets"][0]["surface"]), *event.tablets[1:])
    with pytest.raises(ValueError, match="Invalid tablet"):
        world.to_dict()


def test_rejected_role_and_dig_survive_transcription_of_a_legacy_save():
    world = campaign_world(2, 1)
    event = _rescue(world, "テス", "イヴォ")
    world.year += 300
    actor = world.characters[0]
    actor.location_id = event.tablets[0].site_id
    actor.known_languages = {}
    world.mark_location_visited(actor.location_id)
    sim = Simulator(world, seed=1001, events_per_year=0, adventure_steps_per_year=0, world_changes_per_year=0)
    plan, = excavation_options(sim, actor.char_id)
    excavate(sim, plan)
    key, scholar = plan.key, actor.char_id
    for _ in preview(sim, key, scholar).unknown:
        study(sim, key, scholar)
    assert "イヴォ" in preview(sim, key, scholar).choices
    rejected = study(sim, key, scholar, "イヴォ")
    assert rejected.render_params["chronicle"]["method"] == "reject"

    payload = sim.to_dict()
    raw = next(e for e in payload["world"]["event_records"] if e["record_id"] == event.record_id)
    raw["tablets"][0]["surface"] = event.tablets[0].surface.replace("Tess", "テス").replace("Ivo", "イヴォ")
    loaded = Simulator.from_dict(payload)
    reading = preview(loaded, key, scholar)
    assert "イヴォ" not in reading.choices and reading.infer_role() == "テス"
    assert "Ivo" in reading.text.surface and "Tess" in reading.text.surface
    assert reading.text.translation("ja") == "Ashvalfordで、テスはイヴォを救った。"
    study(loaded, key, scholar, "テス")
    assert key in Archive.current(Simulator.from_dict(loaded.to_dict()).world).published
