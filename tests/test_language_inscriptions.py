"""A discovery, not a preview, owns the inscription and its historical reading."""

from dataclasses import replace

import pytest

from fantasy_simulator.adventure import AdventureRun
from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.adventure.policy import AdventurePolicyEngine
from fantasy_simulator.character import Character
from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.language.state import LanguageEvolutionRecord
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.asset_presenter import asset_lines
from fantasy_simulator.world import World
from fantasy_simulator.world_language.inscriptions import grammar_for, read_inscription

SITE = "loc_the_grey_pass"
LORE = f"artifact:{SITE}:lore"


@pytest.fixture
def before_discovery(monkeypatch):
    world = World()
    hero = Character("Reader", 40, "Female", "Dwarf", "Warrior", char_id="reader", location_id="loc_frostpeak_summit")
    world.add_character(hero)
    sim = Simulator(world, seed=42, adventure_steps_per_year=360)
    run = AdventureRun(hero.char_id, hero.name, hero.location_id, SITE, world.year, adventure_id="inscription",
                       summary_log=["test"], objective=AdventureObjective())
    sim._commit_adventure_start(run, [hero])
    monkeypatch.setattr(AdventurePolicyEngine, "compute_injury_chance", lambda *_: 0)
    monkeypatch.setattr(AdventurePolicyEngine, "compute_loot_chance", lambda *_: 1)
    monkeypatch.setattr(sim.rng, "random", lambda: 0.9)
    monkeypatch.setattr(sim.rng, "choice", lambda values: "lore_fragment" if "lore_fragment" in values else values[0])
    sim.elapsed_days = run.schedule.next_step_tick - 1
    sim._advance_scheduled_adventures()
    assert run.state == "exploring"
    sim.elapsed_days = run.schedule.next_step_tick - 1
    return sim


def test_discovery_stays_fixed_across_same_year_change_roundtrip_and_locale_switch(before_discovery):
    sim = before_discovery
    sim._advance_scheduled_adventures()
    world = sim.world
    item = world.assets.artifacts[LORE]
    assert item.inscription == "zogud do ridad thuk kaz bar rig"
    assert item.creation_year == 1000 and item.inscription_language == "khazic"
    assert world.assets.artifacts[f"artifact:{SITE}:ward"].inscription == ""
    change = LanguageEvolutionRecord(world.year, "khazic", "b", "p")
    world._apply_language_evolution_record(change)
    world.language_evolution_history.append(change)
    current = grammar_for(world).utterance("khazic", "gate_closed", year=world.year)
    assert current.surface != item.inscription
    restored = Simulator.from_dict(sim.to_dict()).world
    assert restored.assets.artifacts[LORE] == item
    before = restored.to_dict()
    locale = get_locale()
    try:
        set_locale("ja")
        assert "番人たちが古い門を閉ざした。" in " ".join(asset_lines(restored, item.custodian))
        set_locale("en")
        assert "The guards closed the old gate." in " ".join(asset_lines(restored, item.custodian))
    finally:
        set_locale(locale)
    assert before == restored.to_dict()


def test_labels_do_not_rewrite_new_inscriptions_and_old_g1_evidence_still_verifies(before_discovery):
    before_discovery._advance_scheduled_adventures()
    world = before_discovery.world
    item = world.assets.artifacts[LORE]
    old = replace(item, inscription_stage="g1:0:51264e2876a12619:62053c4a6235a7c7:gate_closed")
    assert read_inscription(world, old, {"khazic": 100}) is not None
    assert read_inscription(world, replace(old, inscription=old.inscription + "x"), {"khazic": 100}) is None
    original = read_inscription(world, item, {"khazic": 100})
    bundle = world.setting_bundle
    language = next(lang for lang in bundle.world_definition.languages if lang.language_key == "khazic")
    language.display_name = "Edited"
    world.setting_bundle = bundle
    restored = World.from_dict(world.to_dict())
    assert original is not None and read_inscription(restored, item, {"khazic": 100}) == original


def test_unknown_or_unverified_evidence_never_supplies_a_fluent_translation(before_discovery):
    before_discovery._advance_scheduled_adventures()
    world = before_discovery.world
    item = world.assets.artifacts[LORE]
    assert read_inscription(world, replace(item, inscription_stage="old-stage"), {}) is None
    assert read_inscription(world, replace(item, inscription="Other hand"), {}) is None
    reader = world.get_character_by_id("reader")
    for level in (0, 45):
        reader.known_languages = {"khazic": level}
        lines = " ".join(asset_lines(world, item.custodian))
        assert "The guards closed the old gate." not in lines
        assert "番人たちが古い門を閉ざした。" not in lines
        assert ("…" in lines) == (level == 45)
    assert not world.language_evolution_history


def test_contact_can_unlock_one_old_word_without_rewriting_the_stone(before_discovery):
    sim = before_discovery
    sim._advance_scheduled_adventures()
    world = sim.world
    item = world.assets.artifacts[LORE]
    known = {"sindral": 60}
    for root in ("guard", "old", "gate", "close"):
        world.language_evolution_history.append(LanguageEvolutionRecord(
            world.year, "sindral", kind="lexical", payload={"root_key": root, "form": "zzzzzzzzzz"},
        ))
    before = read_inscription(world, item, known)
    assert before.proficiency < 35 and not before.recognized_roots
    loan = grammar_for(world).borrowing("sindral", "gate", source_language="khazic", source_root="gate",
                                        year=world.year)
    world.language_evolution_history.extend([
        loan,
        LanguageEvolutionRecord(world.year, "khazic", kind="lexical",
                                payload={"root_key": "gate", "form": "zzzzzzzzzz"}),
    ])
    restored = Simulator.from_dict(sim.to_dict()).world
    assert restored.assets.artifacts[LORE] == item
    after = read_inscription(restored, item, known)
    assert after.proficiency == 60 and after.recognized_roots == {"gate"}
    assert after.partial_gloss("ja") == "… … … … … 門 …"
    assert after.partial_gloss("en") == "… … … … … gate …"
    assert read_inscription(restored, item, {"sindral": 49}).proficiency < 35


def test_a_fluent_modern_reader_can_miss_a_replaced_word_in_their_own_language(before_discovery):
    sim = before_discovery
    sim._advance_scheduled_adventures()
    world = sim.world
    item = world.assets.artifacts[LORE]
    known = {"khazic": 100}
    original = read_inscription(world, item, known)
    assert original.proficiency == 100 and "gate" in original.words
    world.language_evolution_history.append(LanguageEvolutionRecord(
        world.year, "khazic", kind="lexical", payload={"root_key": "gate", "form": "zzzzzzzzzz"},
    ))
    reading = read_inscription(world, item, known)
    assert reading.text == original.text
    assert reading.words == original.words - {"gate"}
    assert 35 <= reading.proficiency < 75
    assert "gate" not in reading.partial_gloss("en")
    restored = Simulator.from_dict(sim.to_dict()).world
    assert read_inscription(restored, item, known) == reading


@pytest.mark.parametrize(("kind", "payload"), [
    ("syntax", {"parameter": "clause_order", "value": "SVO"}),
    ("morphology", {"morpheme_key": "PST", "form": "zzz"}),
])
def test_a_changed_construction_can_leave_all_words_familiar_but_the_sentence_uncertain(
    before_discovery, kind, payload,
):
    sim = before_discovery
    sim._advance_scheduled_adventures()
    world = sim.world
    item = world.assets.artifacts[LORE]
    known = {"khazic": 90}
    original = read_inscription(world, item, known)
    world.language_evolution_history.append(LanguageEvolutionRecord(world.year, "khazic", kind=kind, payload=payload))
    reading = read_inscription(world, item, known)
    assert reading.words == original.words and reading.text == original.text
    assert reading.proficiency < 75
    assert grammar_for(world).utterance("khazic", "gate_closed", year=world.year).surface != item.inscription


def test_legacy_future_sound_import_is_not_yet_part_of_a_readers_vocabulary(before_discovery):
    sim = before_discovery
    sim._advance_scheduled_adventures()
    world = sim.world
    item = world.assets.artifacts[LORE]
    known = {"khazic": 35}
    original = read_inscription(world, item, known)
    world.language_evolution_history.append(LanguageEvolutionRecord(world.year + 1, "khazic", "b", "p"))
    assert read_inscription(world, item, known) == original
    world.year += 1
    assert read_inscription(world, item, known).words == original.words - {"gate"}


def test_failed_publication_rolls_back_the_new_cache_with_its_text(before_discovery, monkeypatch):
    def fail(*_):
        assert before_discovery.world.assets.artifacts[LORE].inscription
        raise RuntimeError("publication failed")

    sim = before_discovery
    before = sim.world.assets.to_dict()
    monkeypatch.setattr(sim, "_record_adventure_step_result", fail)
    with pytest.raises(RuntimeError, match="publication failed"):
        sim._advance_scheduled_adventures()
    assert sim.world.assets.to_dict() == before
    assert SITE not in sim.world.assets.seeded_sites


def test_old_v9_optional_semantic_fields_can_be_absent_without_backfilling_unknown_words(before_discovery):
    sim = before_discovery
    bundle = sim.world.setting_bundle
    bundle.world_definition.utterance_frames.clear()
    sim.world.apply_setting_bundle(bundle)
    sim._advance_scheduled_adventures()
    old = sim.world.assets.artifacts[LORE]
    assert old.inscription == "" and old.inscription_stage is None
    assert Simulator.from_dict(sim.to_dict()).world.assets.artifacts[LORE] == old


def test_generated_discovery_skips_a_custom_inscription_that_requires_a_name(before_discovery):
    sim = before_discovery
    bundle = sim.world.setting_bundle
    frames = bundle.world_definition.utterance_frames
    index = next(i for i, frame in enumerate(frames) if frame.frame_key == "gate_closed")
    frames[index] = replace(frames[index], roles={**frames[index].roles, "place": "$site"})
    sim.world.apply_setting_bundle(bundle)
    sim._advance_scheduled_adventures()
    item = sim.world.assets.artifacts[LORE]
    assert item.inscription == "" and item.inscription_stage is None


def test_semantic_place_name_preserves_committed_morphemes_across_load_and_later_change():
    from fantasy_simulator.world_language import evolve_existing_endonyms
    from fantasy_simulator.world_location.names import build_toponym_etymology

    world = World()
    bundle = world.setting_bundle
    seed = bundle.world_definition.site_seed_by_id(SITE)
    seed.toponym_roots = ["old", "pass"]
    world.apply_setting_bundle(bundle)
    assert world.location_endonym(SITE) == "Kazkar"
    history = world.location_name_records(SITE)
    assert history[-1].origin.root_keys == ("old", "pass")
    assert history[-1].origin.segments == ("kaz", "kar")
    record = LanguageEvolutionRecord(1000, "khazic", "k", "h", rule_position="initial")
    world._apply_language_evolution_record(record)
    world.language_evolution_history.append(record)
    evolve_existing_endonyms(world, record)
    assert world.location_endonym(SITE) == "Hazkar"
    restored = World.from_dict(world.to_dict())
    assert restored.location_name_records(SITE) == world.location_name_records(SITE)
    etymology = build_toponym_etymology(restored, SITE)
    assert etymology.surface_name == "Hazkar"
    assert [c.surface for c in etymology.components] == ["kaz", "kar"]
    assert etymology.source == "semantic_endonym"


@pytest.mark.parametrize("edit", ["remove_frame", "change_word", "lose_history"])
def test_cannot_erase_the_only_way_to_read_a_recovered_inscription(before_discovery, edit):
    sim = before_discovery
    world = sim.world
    if edit == "lose_history":
        sound = LanguageEvolutionRecord(world.year, "khazic", "b", "p")
        world._apply_language_evolution_record(sound)
        world.language_evolution_history.append(sound)
    sim._advance_scheduled_adventures()
    item = world.assets.artifacts[LORE]
    reading = read_inscription(world, item, {"khazic": 100})
    assert reading and reading.text.surface == item.inscription
    before = sim.to_dict()
    bundle = world.setting_bundle
    frames = bundle.world_definition.utterance_frames
    gate = next(frame for frame in frames if frame.frame_key == "gate_closed")
    if edit == "remove_frame":
        frames.remove(gate)
    elif edit == "change_word":
        gate.roles["patient"] = "road"
    else:
        # The edited language is unrelated. A global rebase would still discard the dated change.
        other = next(lang for lang in bundle.world_definition.languages if lang.language_key == "sindral")
        other.seed_syllables.append("mor")
    with pytest.raises(ValueError, match="inscription"):
        world.apply_setting_bundle(bundle)
    assert sim.to_dict() == before
    restored = Simulator.from_dict(before).world
    assert read_inscription(restored, item, {"khazic": 100}) == reading


def test_unrelated_frames_and_unverifiable_older_inscriptions_do_not_lock_a_setting(before_discovery):
    sim = before_discovery
    sim._advance_scheduled_adventures()
    world = sim.world
    item = world.assets.artifacts[LORE]
    bundle = world.setting_bundle
    frames = bundle.world_definition.utterance_frames
    frames.remove(next(frame for frame in frames if frame.frame_key == "market_record"))
    world.apply_setting_bundle(bundle)
    assert read_inscription(world, item, {"khazic": 100}) is not None
    older = replace(item, inscription_stage="old-stage")
    world.assets.artifacts[LORE] = older
    bundle.world_definition.utterance_frames.clear()
    world.apply_setting_bundle(bundle)
    assert read_inscription(World.from_dict(world.to_dict()), older, {"khazic": 100}) is None
