"""
tests/test_simulator.py - Unit tests for the Simulator class.
"""

from collections import Counter

import pytest

from fantasy_simulator.events import EventResult, WorldEventRecord
from fantasy_simulator.adventure import (
    AdventureChoice,
    AdventureRun,
    POLICY_SWIFT,
    POLICY_TREASURE,
    RETREAT_NEVER,
    RETREAT_ON_SUPPLY,
    RETREAT_ON_TROPHY,
)
from fantasy_simulator.character import Character
from fantasy_simulator.character_creator import CharacterCreator
from fantasy_simulator.content.setting_bundle import (
    NamingRulesDefinition,
    SettingBundle,
    SiteSeedDefinition,
    WorldDefinition,
)
from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World


# ---------------------------------------------------------------------------
# Helpers / Fixtures
# ---------------------------------------------------------------------------

def _make_world(n_chars: int = 6, seed_name_prefix: str = "Hero") -> World:
    """Return a fresh World with *n_chars* random adventurers."""
    world = World()
    creator = CharacterCreator()
    import random
    random.seed(42)
    locs = [loc.id for loc in world.grid.values() if loc.region_type != "dungeon"]
    for i in range(n_chars):
        c = creator.create_random(name=f"{seed_name_prefix}{i}")
        c.location_id = locs[i % len(locs)]
        world.add_character(c)
    return world


@pytest.fixture
def small_world() -> World:
    return _make_world(n_chars=4)


@pytest.fixture
def medium_world() -> World:
    return _make_world(n_chars=10)


@pytest.fixture
def sim_small(small_world) -> Simulator:
    return Simulator(small_world, events_per_year=4, seed=0, population_maintenance_enabled=False)


@pytest.fixture
def sim_medium(medium_world) -> Simulator:
    return Simulator(medium_world, events_per_year=6, seed=7)


@pytest.fixture(autouse=True)
def reset_locale():
    previous = get_locale()
    set_locale("en")
    yield
    set_locale(previous)


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------

class TestSimulatorConstruction:
    def test_world_attached(self, sim_small, small_world):
        assert sim_small.world is small_world

    def test_event_records_empty_at_start(self, sim_small):
        assert sim_small.world.event_records == []

    def test_custom_events_per_year(self, small_world):
        s = Simulator(small_world, events_per_year=15)
        assert s.events_per_year == 15

    def test_seed_reproducibility(self, small_world):
        """Two simulators with the same seed should produce the same canonical event records."""
        w1 = _make_world(n_chars=4)
        w2 = _make_world(n_chars=4)
        # Ensure same starting state by syncing char IDs
        for c1, c2 in zip(w1.characters, w2.characters):
            c2.char_id = c1.char_id
        w2.rebuild_char_index()

        s1 = Simulator(w1, events_per_year=4, seed=99)
        s2 = Simulator(w2, events_per_year=4, seed=99)
        s1.run(years=3)
        s2.run(years=3)
        assert [ev.description for ev in s1.world.event_records] == [ev.description for ev in s2.world.event_records]
        assert s1.world.event_log == s2.world.event_log

    def test_initial_generation_reproducibility_with_rng(self):
        """Using injected RNG for character creation produces identical worlds."""
        import random as _random

        def _make_seeded_world(seed):
            rng = _random.Random(seed)
            world = World()
            creator = CharacterCreator()
            locs = [loc.id for loc in world.grid.values() if loc.region_type != "dungeon"]
            for _ in range(4):
                c = creator.create_random(rng=rng)
                c.location_id = rng.choice(locs)
                world.add_character(c)
            return world

        w1 = _make_seeded_world(seed=555)
        w2 = _make_seeded_world(seed=555)

        assert len(w1.characters) == len(w2.characters)
        for c1, c2 in zip(w1.characters, w2.characters):
            assert c1.char_id == c2.char_id
            assert c1.name == c2.name
            assert c1.race == c2.race
            assert c1.job == c2.job
            assert c1.age == c2.age
            assert c1.strength == c2.strength
            assert c1.intelligence == c2.intelligence
            assert c1.location_id == c2.location_id

        # Full simulation should also match
        s1 = Simulator(w1, events_per_year=4, seed=99)
        s2 = Simulator(w2, events_per_year=4, seed=99)
        s1.run(years=3)
        s2.run(years=3)
        assert [ev.description for ev in s1.world.event_records] == [ev.description for ev in s2.world.event_records]

    def test_seed_fixed_world_generation_is_deterministic(self):
        import random as _random

        def _build_seeded_world(seed):
            rng = _random.Random(seed)
            world = World()
            creator = CharacterCreator()
            locs = [loc.id for loc in world.grid.values() if loc.region_type != "dungeon"]
            for _ in range(6):
                char = creator.create_random(rng=rng)
                char.location_id = rng.choice(locs)
                world.add_character(char)
            return world

        world1 = _build_seeded_world(42)
        world2 = _build_seeded_world(42)

        assert world1.to_dict() == world2.to_dict()

    def test_record_event_ids_do_not_consume_main_rng(self, small_world):
        sim = Simulator(small_world, events_per_year=0, seed=123)
        result = EventResult(
            description="A structured event.",
            event_type="meeting",
            year=small_world.year,
        )

        before = sim.rng.getstate()
        sim._record_event(result, location_id="loc_aethoria_capital")

        assert sim.rng.getstate() == before

    def test_record_event_invalid_metadata_does_not_apply_location_impact(self, small_world):
        sim = Simulator(small_world, events_per_year=0, seed=123)
        location = small_world.get_location_by_id("loc_aethoria_capital")
        before_state = (location.safety, location.mood, location.danger, location.rumor_heat)
        result = EventResult(
            description="Broken battle.",
            event_type="battle",
            year=small_world.year,
            metadata={"render_params": ["not", "a", "dict"]},
        )

        with pytest.raises(ValueError, match="render_params must be a dict"):
            sim._record_event(result, location_id=location.id)

        assert small_world.event_records == []
        assert (location.safety, location.mood, location.danger, location.rumor_heat) == before_state

    def test_record_event_duplicate_id_does_not_apply_second_location_impact(self, small_world):
        sim = Simulator(small_world, events_per_year=0, seed=123)
        location = small_world.get_location_by_id("loc_aethoria_capital")
        result = EventResult(
            description="A battle.",
            event_type="battle",
            year=small_world.year,
            metadata={"record_id": "same_record"},
        )
        sim._record_event(result, location_id=location.id)
        before_state = (location.safety, location.mood, location.danger, location.rumor_heat)

        with pytest.raises(ValueError, match="Duplicate event record ID"):
            sim._record_event(result, location_id=location.id)

        assert len(small_world.event_records) == 1
        assert (location.safety, location.mood, location.danger, location.rumor_heat) == before_state

    def test_record_event_enriches_render_params_with_semantic_ids(self, small_world):
        sim = Simulator(small_world, events_per_year=0, seed=123)
        hero = small_world.characters[0]
        rival = small_world.characters[1]
        result = EventResult(
            description="Hero and rival met.",
            affected_characters=[hero.char_id, rival.char_id],
            event_type="meeting",
            year=small_world.year,
            metadata={
                "summary_key": "events.meeting_positive.summary",
                "render_params": {"name1": hero.name, "name2": rival.name},
            },
        )

        sim._record_event(result, location_id=hero.location_id)

        record = small_world.event_records[-1]
        assert record.render_params["primary_actor_id"] == hero.char_id
        assert record.render_params["secondary_actor_ids"] == [rival.char_id]
        assert record.render_params["actor_ids"] == [hero.char_id, rival.char_id]
        assert record.render_params["location_id"] == hero.location_id
        assert record.render_params["name1"] == hero.name

    def test_record_world_event_invalid_description_does_not_apply_location_impact(self, small_world):
        sim = Simulator(small_world, events_per_year=0, seed=123)
        location = small_world.get_location_by_id("loc_aethoria_capital")
        before_state = (location.safety, location.mood, location.danger, location.rumor_heat)

        with pytest.raises(ValueError, match="description must be a string"):
            sim._record_world_event(123, kind="battle", location_id=location.id)

        assert small_world.event_records == []
        assert (location.safety, location.mood, location.danger, location.rumor_heat) == before_state

    def test_record_world_event_duplicate_id_does_not_apply_second_location_impact(self, small_world):
        class FixedIdRng:
            def getrandbits(self, _bits):
                return 7

        sim = Simulator(small_world, events_per_year=0, seed=123)
        sim.id_rng = FixedIdRng()
        location = small_world.get_location_by_id("loc_aethoria_capital")
        sim._record_world_event("A battle.", kind="battle", location_id=location.id)
        before_state = (location.safety, location.mood, location.danger, location.rumor_heat)

        with pytest.raises(ValueError, match="Duplicate event record ID"):
            sim._record_world_event("Another battle.", kind="battle", location_id=location.id)

        assert len(small_world.event_records) == 1
        assert (location.safety, location.mood, location.danger, location.rumor_heat) == before_state


# ---------------------------------------------------------------------------
# run()
# ---------------------------------------------------------------------------

class TestSimulatorRun:
    def test_year_advances(self, sim_small, small_world):
        start_year = small_world.year
        sim_small.run(years=5)
        assert small_world.year == start_year + 5

    def test_event_records_populated(self, sim_small):
        sim_small.run(years=3)
        assert len(sim_small.world.event_records) > 0

    def test_event_log_populated(self, sim_small, small_world):
        sim_small.run(years=3)
        assert len(small_world.event_log) > 0

    def test_run_zero_years(self, sim_small, small_world):
        start_year = small_world.year
        sim_small.run(years=0)
        assert small_world.year == start_year
        assert sim_small.world.event_records == []

    def test_characters_age_during_run(self, sim_small, small_world):
        """Aging events should increment character ages over time."""
        initial_ages = {c.char_id: c.age for c in small_world.characters}
        sim_small.run(years=10)
        aged = [
            c for c in small_world.characters
            if c.age > initial_ages[c.char_id]
        ]
        assert len(aged) > 0

    def test_some_characters_may_die(self):
        """Over a long simulation, at least some characters should perish."""
        world = _make_world(n_chars=8)
        # Give them advanced ages to increase mortality
        for c in world.characters:
            c.age = 70
        s = Simulator(world, events_per_year=6, seed=1)
        s.run(years=20)
        dead = [c for c in world.characters if not c.alive]
        assert len(dead) > 0

    def test_no_chars_world_safe(self):
        """A world with no characters should not crash."""
        world = World()
        s = Simulator(world, events_per_year=4, seed=0)
        s.run(years=5)
        assert world.year == 1005

    def test_advance_years_public_api(self, sim_small, small_world):
        start_year = small_world.year
        sim_small.advance_years(2)
        assert small_world.year == start_year + 2

    def test_advance_days_public_api_preserves_partial_month_cursor(self):
        world = _make_world(n_chars=2)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=1)

        sim.advance_days(5)

        assert world.year == 1000
        assert sim.current_month == 1
        assert sim.current_day == 6
        assert sim.elapsed_days == 5


# ---------------------------------------------------------------------------
# get_summary()
# ---------------------------------------------------------------------------

class TestGetSummary:
    def test_returns_string(self, sim_small):
        sim_small.run(years=5)
        summary = sim_small.get_summary()
        assert isinstance(summary, str)

    def test_contains_world_name(self, sim_small):
        sim_small.run(years=2)
        summary = sim_small.get_summary()
        assert "Aethoria" in summary

    def test_contains_final_year(self, sim_small, small_world):
        sim_small.run(years=5)
        summary = sim_small.get_summary()
        assert str(small_world.year) in summary

    def test_contains_event_counts(self, sim_small):
        sim_small.run(years=3)
        summary = sim_small.get_summary()
        assert "Total events" in summary

    def test_before_run_no_crash(self, sim_small):
        summary = sim_small.get_summary()
        assert isinstance(summary, str)

    def test_notable_moments_render_with_current_locale(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        rival = Character("Rival", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(hero)
        world.add_character(rival)
        sim = Simulator(world, events_per_year=0, seed=1)
        sim._record_event(
            EventResult(
                description="Hero defeated Rival, who did not survive the encounter.",
                affected_characters=[hero.char_id, rival.char_id],
                event_type="battle_fatal",
                year=world.year,
                metadata={
                    "summary_key": "events.battle_fatal.summary",
                    "render_params": {"winner": "Hero", "loser": "Rival"},
                },
            ),
            location_id=hero.location_id,
        )

        set_locale("ja")
        summary = sim.get_summary()

        assert "Hero は Rival に勝利したが、Rival はその戦いを生き延びられなかった。" in summary
        assert "Hero defeated Rival, who did not survive the encounter." not in summary


# ---------------------------------------------------------------------------
# get_character_story()
# ---------------------------------------------------------------------------

class TestGetCharacterStory:
    def test_returns_string(self, sim_small, small_world):
        sim_small.run(years=5)
        char = small_world.characters[0]
        story = sim_small.get_character_story(char.char_id)
        assert isinstance(story, str)

    def test_contains_char_name(self, sim_small, small_world):
        sim_small.run(years=3)
        char = small_world.characters[0]
        story = sim_small.get_character_story(char.char_id)
        assert char.name in story

    def test_unknown_id_returns_message(self, sim_small):
        story = sim_small.get_character_story("nonexistent_id_xyz")
        assert "No character" in story

    def test_story_includes_history(self, sim_small, small_world):
        sim_small.run(years=5)
        char = small_world.characters[0]
        # History should have been populated
        story = sim_small.get_character_story(char.char_id)
        # The stat block is always present
        assert "STR" in story

    def test_story_resolves_relation_names(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior")
        friend = Character("Friend", 24, "Female", "Elf", "Mage")
        world.add_character(hero)
        world.add_character(friend)
        hero.add_relation_tag(friend.char_id, "friend")

        sim = Simulator(world, events_per_year=0, seed=1)
        story = sim.get_character_story(hero.char_id)

        assert "Friend" in story
        assert friend.char_id[:8] not in story

    def test_story_uses_world_location_names_for_custom_bundle_ids(self):
        world = World(name="Clockwork")
        world.setting_bundle = SettingBundle(
            schema_version=1,
            world_definition=WorldDefinition(
                world_key="clockwork",
                display_name="Clockwork",
                lore_text="Clockwork lore",
                site_seeds=[
                    SiteSeedDefinition(
                        location_id="hub_primary",
                        name="Clockwork Hub",
                        description="A central custom site.",
                        region_type="city",
                        x=0,
                        y=0,
                    ),
                ],
                naming_rules=NamingRulesDefinition(last_names=["Gear"]),
            ),
        )
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="hub_primary")
        world.add_character(hero)

        sim = Simulator(world, events_per_year=0, seed=1)
        story = sim.get_character_story(hero.char_id)

        assert "Clockwork Hub" in story
        assert "Hub Primary" not in story

    def test_all_stories_no_crash(self, sim_small):
        sim_small.run(years=3)
        all_stories = sim_small.get_all_stories()
        assert isinstance(all_stories, str)

    def test_story_combines_canonical_event_records_with_supplemental_history(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(hero)
        hero.history.append("Born beneath a comet.")
        world.record_event(
            WorldEventRecord(
                record_id="story_canonical_1",
                kind="meeting",
                year=world.year,
                month=1,
                primary_actor_id=hero.char_id,
                description="Canonical story event",
                severity=2,
            )
        )
        sim = Simulator(world, events_per_year=0, seed=1)

        story = sim.get_character_story(hero.char_id)

        assert "Canonical story event" in story
        assert "Born beneath a comet." in story
        assert story.index("Born beneath a comet.") < story.index("Canonical story event")

    def test_story_hides_legacy_year_lines_when_canonical_records_exist(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(hero)
        hero.history.extend([
            "Born beneath a comet.",
            "Year 1000: Turned 26.",
            "1001年: 修行した。",
        ])
        world.record_event(
            WorldEventRecord(
                record_id="story_canonical_1",
                kind="meeting",
                year=world.year,
                month=1,
                primary_actor_id=hero.char_id,
                description="Canonical story event",
                severity=2,
            )
        )
        sim = Simulator(world, events_per_year=0, seed=1)

        story = sim.get_character_story(hero.char_id)

        assert "Canonical story event" in story
        assert "Born beneath a comet." in story
        assert "Turned 26" not in story
        assert "修行した" not in story

    def test_story_hides_mechanical_relationship_deltas(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        friend = Character("Friend", 24, "Female", "Elf", "Mage", location_id="loc_aethoria_capital")
        world.add_character(hero)
        world.add_character(friend)
        world.record_event(
            WorldEventRecord(
                record_id="story_meeting_1",
                kind="meeting",
                year=world.year,
                month=1,
                primary_actor_id=hero.char_id,
                secondary_actor_ids=[friend.char_id],
                description=(
                    "Hero and Friend had a pleasant exchange at Aethoria Capital. "
                    "(Hero->Friend: +12 / Friend->Hero: +8 / Avg: +10)"
                ),
                severity=2,
            )
        )
        sim = Simulator(world, events_per_year=0, seed=1)

        story = sim.get_character_story(hero.char_id)

        assert "Hero and Friend had a pleasant exchange" in story
        assert "Hero->Friend" not in story
        assert "Avg:" not in story

    def test_story_deduplicates_compacted_entries(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        friend = Character("Friend", 24, "Female", "Elf", "Mage", location_id="loc_aethoria_capital")
        world.add_character(hero)
        world.add_character(friend)
        for index, delta in enumerate(("+12", "+8"), start=1):
            world.record_event(
                WorldEventRecord(
                    record_id=f"story_meeting_{index}",
                    kind="meeting",
                    year=world.year,
                    month=index,
                    primary_actor_id=hero.char_id,
                    secondary_actor_ids=[friend.char_id],
                    description=(
                        "Hero and Friend had a pleasant exchange at Aethoria Capital. "
                        f"(Hero->Friend: {delta} / Friend->Hero: +8 / Avg: +10)"
                    ),
                    severity=2,
                )
            )
        sim = Simulator(world, events_per_year=0, seed=1)

        story = sim.get_character_story(hero.char_id)

        assert story.count("Hero and Friend had a pleasant exchange at Aethoria Capital.") == 1

    def test_story_keeps_legacy_year_lines_without_canonical_records(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(hero)
        hero.history.append("Year 1000: Turned 26.")
        sim = Simulator(world, events_per_year=0, seed=1)

        story = sim.get_character_story(hero.char_id)

        assert "Year 1000: Turned 26." in story

    def test_story_renders_canonical_records_with_current_locale(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        rival = Character("Rival", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(hero)
        world.add_character(rival)
        hero.history.append("Hero defeated Rival.")
        sim = Simulator(world, events_per_year=0, seed=1)
        sim._record_event(
            EventResult(
                description="Hero defeated Rival.",
                affected_characters=[hero.char_id, rival.char_id],
                event_type="battle",
                year=world.year,
                metadata={
                    "summary_key": "events.battle_result.summary",
                    "render_params": {"winner": "Hero", "loser": "Rival", "loser_injury_status": "none"},
                },
            ),
            location_id=hero.location_id,
        )

        set_locale("ja")
        story = sim.get_character_story(hero.char_id)

        assert "Hero は Rival に勝利した。" in story
        assert story.count("Hero defeated Rival.") == 0

    def test_story_orders_legacy_undated_records_by_nominal_date(self):
        world = World()
        hero = Character("Hero", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(hero)
        world.event_records.extend(
            [
                WorldEventRecord(
                    record_id="story_dated_early",
                    kind="meeting",
                    year=1000,
                    month=1,
                    day=1,
                    absolute_day=10,
                    primary_actor_id=hero.char_id,
                    description="Earlier dated event",
                    severity=2,
                ),
                WorldEventRecord(
                    record_id="story_legacy_late",
                    kind="battle",
                    year=1001,
                    month=1,
                    day=1,
                    absolute_day=0,
                    primary_actor_id=hero.char_id,
                    description="Later legacy undated event",
                    severity=2,
                ),
            ]
        )
        sim = Simulator(world, events_per_year=0, seed=1)

        story = sim.get_character_story(hero.char_id)

        assert story.index("Earlier dated event") < story.index("Later legacy undated event")


# ---------------------------------------------------------------------------
# get_event_log()
# ---------------------------------------------------------------------------

class TestGetEventLog:
    def test_returns_list(self, sim_small):
        sim_small.run(years=3)
        log = sim_small.get_event_log()
        assert isinstance(log, list)

    def test_last_n_works(self, sim_small):
        sim_small.run(years=5)
        full = sim_small.get_event_log()
        last5 = sim_small.get_event_log(last_n=5)
        assert len(last5) <= 5
        assert last5 == full[-5:]

    def test_last_n_exceeds_log_length(self, sim_small):
        sim_small.run(years=1)
        log = sim_small.get_event_log()
        last_big = sim_small.get_event_log(last_n=9999)
        assert last_big == log


# ---------------------------------------------------------------------------
# events_by_kind()
# ---------------------------------------------------------------------------

class TestEventsByKind:
    def test_returns_list(self, sim_small):
        sim_small.run(years=5)
        results = sim_small.events_by_kind("meeting")
        assert isinstance(results, list)

    def test_all_results_match_type(self, sim_small):
        sim_small.run(years=5)
        battles = sim_small.events_by_kind("battle")
        assert all(e.kind == "battle" for e in battles)

    def test_unknown_type_empty_list(self, sim_small):
        sim_small.run(years=3)
        results = sim_small.events_by_kind("dragon_attack")
        assert results == []


# ---------------------------------------------------------------------------
# Integration: CharacterCreator → World → Simulator
# ---------------------------------------------------------------------------

class TestFullIntegration:
    def test_template_chars_survive_simulation(self):
        creator = CharacterCreator()
        world = World()
        for tmpl in ["warrior", "mage", "rogue", "healer"]:
            c = creator.create_from_template(tmpl)
            world.add_character(c)
        # Pad world with random NPCs
        for _ in range(4):
            world.add_character(creator.create_random())

        s = Simulator(world, events_per_year=5, seed=42)
        s.run(years=10)
        assert len(s.world.event_records) > 0
        # World year advanced
        assert world.year == 1010

    def test_custom_char_appears_in_story(self):
        creator = CharacterCreator()
        world = World()
        hero = creator.create_from_template("paladin", name="Sir Aldric")
        world.add_character(hero)
        for _ in range(5):
            world.add_character(creator.create_random())

        s = Simulator(world, events_per_year=6, seed=0)
        s.run(years=5)
        story = s.get_character_story(hero.char_id)
        assert "Sir Aldric" in story


class TestSimulatorSerialization:
    def test_round_trip_preserves_core_state(self):
        world = _make_world(n_chars=5)
        sim = Simulator(world, events_per_year=2, adventure_steps_per_year=4, seed=3)
        sim.run(years=2)

        restored = Simulator.from_dict(sim.to_dict())

        assert restored.world.year == sim.world.year
        assert len(restored.world.characters) == len(sim.world.characters)
        assert restored.events_per_year == sim.events_per_year
        assert restored.adventure_steps_per_year == sim.adventure_steps_per_year
        assert len(restored.world.event_records) == len(sim.world.event_records)
        assert len(restored.world.completed_adventures) == len(sim.world.completed_adventures)

    def test_save_and_load_snapshot_file(self, tmp_path):
        world = _make_world(n_chars=4)
        sim = Simulator(world, events_per_year=1, adventure_steps_per_year=2, seed=5)
        sim.run(years=1)

        path = tmp_path / "snapshot.json"
        save_simulation(sim, str(path))
        restored = load_simulation(str(path))

        assert restored.world.name == sim.world.name
        assert restored.world.event_log == sim.world.event_log
        assert [c.name for c in restored.world.characters] == [
            c.name for c in sim.world.characters
        ]

    def test_loaded_snapshot_continues_with_same_rng_sequence(self, tmp_path):
        world_a = _make_world(n_chars=5)
        world_b = _make_world(n_chars=5)
        for c1, c2 in zip(world_a.characters, world_b.characters):
            c2.char_id = c1.char_id
        world_b.rebuild_char_index()

        sim_a = Simulator(world_a, events_per_year=3, adventure_steps_per_year=2, seed=17)
        sim_b = Simulator(world_b, events_per_year=3, adventure_steps_per_year=2, seed=17)

        sim_a.run(years=2)
        sim_b.run(years=2)

        path = tmp_path / "snapshot_rng.json"
        save_simulation(sim_a, str(path))
        restored = load_simulation(str(path))

        restored.run(years=3)
        sim_b.run(years=3)

        assert restored.world.year == sim_b.world.year
        assert restored.world.event_log == sim_b.world.event_log
        assert [ev.description for ev in restored.world.event_records] == [
            ev.description for ev in sim_b.world.event_records
        ]

    def test_save_and_load_preserves_locale(self, tmp_path):
        set_locale("ja")
        world = _make_world(n_chars=3)
        sim = Simulator(world, events_per_year=1, adventure_steps_per_year=1, seed=11)

        path = tmp_path / "snapshot_locale.json"
        save_simulation(sim, str(path))
        set_locale("en")
        load_simulation(str(path))

        assert get_locale() == "ja"

    def test_round_trip_preserves_world_memory_template_cooldowns(self):
        world = _make_world(n_chars=2)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=21)
        sim.memorial_template_history.record("memorial_epitaph_beloved")
        sim.alias_template_history.record("alias_rest_site")

        restored = Simulator.from_dict(sim.to_dict())

        assert restored.memorial_template_history.choose(
            ["memorial_epitaph_beloved", "memorial_epitaph_default"]
        ) == "memorial_epitaph_default"
        assert restored.alias_template_history.choose(
            ["alias_rest_site", "alias_death_site"]
        ) == "alias_death_site"

    def test_save_and_load_preserves_pending_choice_ids_across_locale_change(self, tmp_path):
        set_locale("ja")
        world = World()
        char = Character("Aldric", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(char)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=1, seed=1)
        run = AdventureRun(
            character_id=char.char_id,
            character_name=char.name,
            origin=char.location_id,
            destination="loc_sunken_ruins",
            year_started=world.year,
            state="waiting_for_choice",
        )
        run.pending_choice = AdventureChoice(
            prompt="test",
            options=["press_on", "proceed_cautiously", "retreat"],
            default_option="proceed_cautiously",
            context="approach",
        )
        char.active_adventure_id = run.adventure_id
        world.add_adventure(run)

        path = tmp_path / "snapshot_pending_choice.json"
        save_simulation(sim, str(path))
        set_locale("en")
        restored = load_simulation(str(path))

        pending = restored.get_pending_adventure_choices()
        assert pending
        assert pending[0]["default_option"] == "proceed_cautiously"

    def test_seed_fixed_12_years_snapshot_is_deterministic(self):
        import random as _random

        def _build_seeded_world(seed):
            rng = _random.Random(seed)
            world = World()
            creator = CharacterCreator()
            locs = [loc.id for loc in world.grid.values() if loc.region_type != "dungeon"]
            for _ in range(6):
                char = creator.create_random(rng=rng)
                char.location_id = rng.choice(locs)
                world.add_character(char)
            return world

        sim1 = Simulator(_build_seeded_world(42), events_per_year=4, adventure_steps_per_year=2, seed=99)
        sim2 = Simulator(_build_seeded_world(42), events_per_year=4, adventure_steps_per_year=2, seed=99)

        for _ in range(12):
            sim1.advance_years(1)
            sim2.advance_years(1)

        assert sim1.to_dict() == sim2.to_dict()


class TestAdvanceUntilPauseCounters:
    def test_years_advanced_counts_year_boundary_crossings(self):
        world = _make_world(n_chars=2)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=1)

        start_year = world.year
        target_day = world.days_per_year + 5
        calls = {"count": 0}

        def _check_pause():
            calls["count"] += 1
            if calls["count"] > target_day:
                return "pending_decision"
            return None

        sim._check_pause_conditions = _check_pause
        sim._collect_pause_conditions = lambda: ["pending_decision"]
        sim._pause_context_for_reason = lambda reason: {}

        result = sim.advance_until_pause(max_years=2)

        assert world.year == start_year + 1
        assert result["years_advanced"] == 1
        assert result["pause_reason"] == "pending_decision"


class TestInjuryRecovery:
    def test_injured_character_can_recover_during_year(self):
        world = _make_world(n_chars=1)
        char = world.characters[0]
        char.injury_status = "injured"
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=1)

        sim.rng = type(
            "FixedRng",
            (),
            {
                "random": lambda self: 0.0,
                "choice": lambda self, options: options[0],
                "randint": lambda self, lo, hi: lo,
            },
        )()
        sim._run_year()

        assert char.injury_status == "none"
        assert any("recovered from earlier adventure injuries" in entry.lower() for entry in world.event_log)
        assert any("Recovered from earlier adventure injuries." in entry for entry in char.history)

    def test_injured_character_does_not_start_adventure_before_recovery(self):
        world = _make_world(n_chars=1)
        char = world.characters[0]
        char.injury_status = "injured"
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=1)

        sim.rng = type(
            "FixedRng",
            (),
            {
                "random": lambda self: 0.9,
                "choice": lambda self, options: options[0],
                "randint": lambda self, lo, hi: lo,
            },
        )()
        sim._run_year()

        assert char.injury_status == "injured"
        assert char.active_adventure_id is None
        assert world.active_adventures == []


class TestAdventureSafety:
    def test_dead_character_adventure_is_not_advanced(self):
        world = World()
        char = Character("Aldric", 95, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(char)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=3, seed=1)

        sim.rng = type(
            "FixedRng",
            (),
            {
                "random": lambda self: 0.0,
                "choice": lambda self, options: options[0],
                "randint": lambda self, lo, hi: lo,
                "choices": lambda self, population, weights=None, k=1: [population[0]] * k,
                "sample": lambda self, population, k: list(population[:k]),
            },
        )()

        sim._maybe_start_adventure()
        run = world.active_adventures[0]
        run.steps_taken = 0
        sim.event_system.event_death(char, world, rng=sim.rng)

        sim._advance_adventures()

        assert world.active_adventures == []
        assert len(world.completed_adventures) == 1
        assert world.completed_adventures[0].outcome == "death"
        assert world.completed_adventures[0].steps_taken == 0

    def test_adventure_summary_uses_localized_status(self):
        set_locale("en")
        world = World()
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=1)
        run = AdventureRun(
            character_id="hero1",
            character_name="Aldric",
            origin="loc_aethoria_capital",
            destination="loc_thornwood",
            year_started=1000,
            state="waiting_for_choice",
        )
        world.add_adventure(run)

        summaries = sim.get_adventure_summaries()

        assert "[waiting_for_choice]" not in summaries[0]
        assert "[waiting for choice]" in summaries[0]

    def test_start_party_adventure_sets_retreat_rule_from_policy(self, monkeypatch):
        world = _make_world(n_chars=4)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=7)
        monkeypatch.setattr(
            "fantasy_simulator.simulation.adventure_coordinator.select_party_policy",
            lambda members, rng: POLICY_SWIFT,
        )

        candidates = [c for c in world.characters if c.alive]
        sim._start_party_adventure(candidates)
        run = world.active_adventures[0]

        assert run.policy == POLICY_SWIFT
        assert run.retreat_rule == RETREAT_ON_SUPPLY

    def test_party_formation_prefers_same_location(self, monkeypatch):
        world = World()
        leader = Character("Leader", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        nearby = Character("Nearby", 25, "Female", "Human", "Mage", location_id="loc_aethoria_capital")
        far = Character("Far", 25, "Female", "Human", "Rogue", location_id="loc_thornwood")
        world.add_character(leader)
        world.add_character(nearby)
        world.add_character(far)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=11)

        class FixedPartyRng:
            def random(self):
                return 0.0

            def choice(self, options):
                if leader in options:
                    return leader
                if 2 in options:
                    return 2
                return options[0]

            def sample(self, population, k):
                return list(population[:k])

            def choices(self, population, weights=None, k=1):
                return [population[0]] * k

            def randint(self, lo, hi):
                return lo

        sim.rng = FixedPartyRng()
        sim.id_rng = FixedPartyRng()
        monkeypatch.setattr(
            "fantasy_simulator.simulation.adventure_coordinator.select_party_policy",
            lambda members, rng: POLICY_TREASURE,
        )

        sim._start_party_adventure([leader, nearby, far])
        run = world.active_adventures[0]
        assert nearby.char_id in set(run.member_ids)
        assert far.char_id not in set(run.member_ids)
        assert run.retreat_rule == RETREAT_ON_TROPHY

    def test_party_formation_does_not_snap_remote_companions_into_party(self, monkeypatch):
        world = World()
        leader = Character("Leader", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        far = Character("Far", 25, "Female", "Human", "Rogue", location_id="loc_thornwood")
        world.add_character(leader)
        world.add_character(far)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=0, seed=11)

        class FixedPartyRng:
            def random(self):
                return 0.0

            def choice(self, options):
                if leader in options:
                    return leader
                if 2 in options:
                    return 2
                return options[0]

            def sample(self, population, k):
                return list(population[:k])

            def choices(self, population, weights=None, k=1):
                return [population[0]] * k

            def randint(self, lo, hi):
                return lo

        sim.rng = FixedPartyRng()
        sim.id_rng = FixedPartyRng()
        monkeypatch.setattr(
            "fantasy_simulator.simulation.adventure_coordinator.select_party_policy",
            lambda members, rng: POLICY_TREASURE,
        )

        sim._start_party_adventure([leader, far])
        run = world.active_adventures[0]

        assert run.member_ids == [leader.char_id]
        assert far.char_id not in set(run.member_ids)

    def test_companion_death_triggers_death_side_effects_for_companion(self):
        world = World()
        leader = Character("Leader", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        companion = Character("Companion", 25, "Female", "Human", "Mage", location_id="loc_aethoria_capital")
        companion.injury_status = "dying"
        world.add_character(leader)
        world.add_character(companion)
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=1, seed=1)

        run = AdventureRun(
            character_id=leader.char_id,
            character_name=leader.name,
            origin=leader.location_id,
            destination="loc_thornwood",
            year_started=world.year,
            state="exploring",
            member_ids=[leader.char_id, companion.char_id],
            policy="assault",
            retreat_rule=RETREAT_NEVER,
        )
        run._compute_injury_chance = lambda members: 0.1
        leader.active_adventure_id = run.adventure_id
        companion.active_adventure_id = run.adventure_id
        world.add_adventure(run)

        class FixedRng:
            def __init__(self):
                self.values = iter([0.99, 0.05])

            def random(self):
                return next(self.values, 0.99)

            def choice(self, options):
                return next(
                    (member for member in options if getattr(member, "char_id", None) == companion.char_id), options[0],
                )

            def sample(self, population, k):
                return list(population[:k])

        seen = []

        def _record_death_effects(char, _world):
            seen.append(char.char_id)

        sim.rng = FixedRng()
        sim.event_system.handle_death_side_effects = _record_death_effects
        sim._advance_adventures()

        assert companion.char_id in seen


class TestJapaneseLocaleSummary:
    @pytest.fixture(autouse=True)
    def _locale(self):
        prev = get_locale()
        set_locale("ja")
        yield
        set_locale(prev)

    def test_summary_event_types_in_japanese(self):
        world = _make_world(n_chars=4)
        sim = Simulator(world, events_per_year=4, seed=42)
        sim.run(years=5)
        summary = sim.get_summary()

        # Event type names should be in Japanese, not raw English identifiers
        assert "回" in summary
        # At least one localized event type should appear
        ja_types = ["出会い", "旅", "技能訓練", "発見", "戦闘", "加齢", "結婚", "死亡"]
        assert any(t in summary for t in ja_types)

    def test_character_story_race_job_in_japanese(self):
        world = World()
        char = Character("Aldric", 25, "Male", "Human", "Warrior", location_id="loc_aethoria_capital")
        world.add_character(char)
        sim = Simulator(world, events_per_year=0, seed=1)

        story = sim.get_character_story(char.char_id)

        assert "人間" in story
        assert "戦士" in story


class TestWorldEventRecordIntegration:
    def test_simulation_creates_event_records(self, small_world):
        sim = Simulator(small_world, seed=42)
        sim.advance_years(2)
        assert len(sim.world.event_records) > 0

    def test_legacy_history_entries_are_mirrored_into_event_records(self, small_world):
        sim = Simulator(small_world, seed=42)
        sim.advance_years(2)

        structured_keys = {
            (record.year, record.kind, record.description)
            for record in sim.world.event_records
        }
        assert structured_keys

    def test_simulator_log_entries_are_mirrored_into_event_records(self):
        world = _make_world(n_chars=1)
        char = world.characters[0]
        char.injury_status = "injured"
        sim = Simulator(world, events_per_year=0, adventure_steps_per_year=4, seed=1)

        sim.rng = type(
            "FixedRng",
            (),
            {
                "random": lambda self: next(self.values, 0.0),
                "choice": lambda self, options: options[0],
                "randint": lambda self, lo, hi: lo,
                "values": iter([0.0] * 64),
            },
        )()

        sim._run_year()

        log_counter = Counter(
            entry.split("] ", 1)[1] if "] " in entry else entry
            for entry in world.event_log
        )
        record_counter = Counter(record.description for record in world.event_records)

        assert log_counter <= record_counter
        assert any(record.kind == "injury_recovery" for record in world.event_records)

    def test_event_records_have_valid_kinds(self, small_world):
        sim = Simulator(small_world, seed=42)
        sim.advance_years(1)
        for record in sim.world.event_records:
            assert record.kind != ""
            assert record.year > 0

    def test_event_records_have_location_ids(self, small_world):
        sim = Simulator(small_world, seed=42)
        sim.advance_years(3)
        records_with_location = [r for r in sim.world.event_records if r.location_id is not None]
        assert len(records_with_location) > 0

    def test_event_records_queryable_by_year(self, small_world):
        sim = Simulator(small_world, seed=42)
        sim.advance_years(3)
        year_records = sim.world.get_events_by_year(1001)
        assert isinstance(year_records, list)

    def test_event_records_saved_and_loaded(self, small_world, tmp_path):
        sim = Simulator(small_world, seed=42)
        sim.advance_years(2)
        original_count = len(sim.world.event_records)
        assert original_count > 0

        path = tmp_path / "test.json"
        save_simulation(sim, str(path))
        restored = load_simulation(str(path))
        assert restored is not None
        assert len(restored.world.event_records) == original_count

    def test_relation_tag_sources_include_canonical_event_record_id(self, small_world):
        sim = Simulator(small_world, events_per_year=0, seed=42)
        char1, char2 = sim.world.characters[0], sim.world.characters[1]
        result = sim.event_system.event_battle(char1, char2, sim.world, rng=sim.rng)
        sim._record_event(result, location_id=char1.location_id)
        record_id = sim.world.event_records[-1].record_id
        key1 = f"{char2.char_id}:rival"
        key2 = f"{char1.char_id}:rival"
        assert char1.relation_tag_sources.get(key1) == [record_id]
        assert char2.relation_tag_sources.get(key2) == [record_id]

    def test_adventure_event_records_form_direct_causal_chain(self, small_world):
        sim = Simulator(small_world, events_per_year=0, adventure_steps_per_year=1, seed=42)
        adventurer = sim.world.characters[0]

        sim._start_solo_adventure([adventurer])
        run = sim.world.active_adventures[0]
        start_record = sim.world.get_event_by_id(run.related_event_ids[-1])
        sim.elapsed_days = run.schedule.next_step_tick - 1
        sim._advance_scheduled_adventures()

        adventure_records = [
            record for record in sim.world.event_records
            if record.kind.startswith("adventure_") and record.primary_actor_id == adventurer.char_id
        ]

        assert start_record is not None
        assert len(adventure_records) >= 2
        assert adventure_records[1].cause_event_ids == [start_record.record_id]
        assert run.related_event_ids[-1] == adventure_records[1].record_id


# ---------------------------------------------------------------------------
# Seasonal Modifiers (design §5.7)
# ---------------------------------------------------------------------------

class TestSeasonalModifiers:
    """Tarn Adams: Seasons should meaningfully affect world conditions."""

    def test_winter_mountain_increases_danger(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=0, seed=1)
        mountain_locs = [loc for loc in world.grid.values() if loc.region_type == "mountain"]
        if not mountain_locs:
            pytest.skip("No mountain locations in default world")
        loc = mountain_locs[0]
        original_danger = loc.danger
        sim._apply_seasonal_modifiers(1)  # January = winter
        assert loc.danger > original_danger or loc.danger == 100  # clamped at 100
        sim._revert_seasonal_modifiers()
        assert loc.danger == original_danger

    def test_non_winter_no_mountain_modifier(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=0, seed=1)
        mountain_locs = [loc for loc in world.grid.values() if loc.region_type == "mountain"]
        if not mountain_locs:
            pytest.skip("No mountain locations in default world")
        loc = mountain_locs[0]
        original_danger = loc.danger
        sim._apply_seasonal_modifiers(7)  # July = summer
        assert loc.danger == original_danger
        sim._revert_seasonal_modifiers()

    def test_summer_city_increases_traffic(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=0, seed=1)
        city_locs = [loc for loc in world.grid.values() if loc.region_type == "city"]
        if not city_locs:
            pytest.skip("No city locations in default world")
        loc = city_locs[0]
        original_traffic = loc.traffic
        sim._apply_seasonal_modifiers(7)  # July = summer
        assert loc.traffic >= original_traffic
        sim._revert_seasonal_modifiers()
        assert loc.traffic == original_traffic

    def test_spring_village_increases_mood(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=0, seed=1)
        village_locs = [loc for loc in world.grid.values() if loc.region_type == "village"]
        if not village_locs:
            pytest.skip("No village locations in default world")
        loc = village_locs[0]
        original_mood = loc.mood
        sim._apply_seasonal_modifiers(4)  # April = spring
        assert loc.mood >= original_mood
        sim._revert_seasonal_modifiers()
        assert loc.mood == original_mood

    def test_autumn_forest_increases_danger(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=0, seed=1)
        forest_locs = [loc for loc in world.grid.values() if loc.region_type == "forest"]
        if not forest_locs:
            pytest.skip("No forest locations in default world")
        loc = forest_locs[0]
        original_danger = loc.danger
        sim._apply_seasonal_modifiers(10)  # October = autumn
        assert loc.danger > original_danger or loc.danger == 100
        sim._revert_seasonal_modifiers()
        assert loc.danger == original_danger

    def test_summer_sea_increases_traffic(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=0, seed=1)
        loc = next((site for site in world.grid.values() if site.region_type == "sea"), None)
        if loc is None:
            loc = next(iter(world.grid.values()))
            loc.region_type = "sea"
        loc.traffic, loc.danger = 93, 6
        sim._apply_seasonal_modifiers(7)  # July = summer
        assert (loc.traffic, loc.danger) == (100, 0)
        restored = Simulator.from_dict(sim.to_dict())
        for current in (sim, restored):
            current._revert_seasonal_modifiers()
            site = current.world.get_location_by_id(loc.id)
            assert (site.traffic, site.danger) == (93, 6)

    def test_winter_forest_increases_danger(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=0, seed=1)
        forest_locs = [loc for loc in world.grid.values() if loc.region_type == "forest"]
        if not forest_locs:
            pytest.skip("No forest locations in default world")
        loc = forest_locs[0]
        original_danger = loc.danger
        sim._apply_seasonal_modifiers(1)  # January = winter
        assert loc.danger > original_danger or loc.danger == 100
        sim._revert_seasonal_modifiers()
        assert loc.danger == original_danger

    def test_get_season_helper(self):
        assert World.get_season(1) == "winter"
        assert World.get_season(3) == "spring"
        assert World.get_season(7) == "summer"
        assert World.get_season(10) == "autumn"
        assert World.get_season(12) == "winter"

    def test_run_year_applies_seasonal_modifiers_with_event_months(self):
        world = World(name="TestWorld", year=1000)
        sim = Simulator(world, events_per_year=3, seed=123)
        applied_months = []
        original_apply = sim._apply_seasonal_modifiers

        def _tracking_apply(month):
            applied_months.append(month)
            return original_apply(month)

        sim._apply_seasonal_modifiers = _tracking_apply
        sim._run_year()
        # All 12 months should be observed since _run_year now processes every month
        assert len(applied_months) == 12
        assert set(applied_months) == set(range(1, 13))


# ---------------------------------------------------------------------------
# Recovery stages (design §8)
# ---------------------------------------------------------------------------

class TestStagedInjuryRecovery:
    """Design §8: Staged recovery serious→injured→none."""

    def test_serious_can_recover_to_injured(self):
        world = World(name="TestWorld", year=1000)
        char = Character(
            name="Wounded", age=30, gender="male", race="Human", job="Warrior",
            strength=50, dexterity=50, constitution=50,
            injury_status="serious",
        )
        world.add_character(char)
        sim = Simulator(world, events_per_year=0, seed=1)
        # Run many years to get the 30% recovery
        recovered = False
        for _ in range(50):
            sim._recover_injuries()
            if char.injury_status == "injured":
                recovered = True
                break
        assert recovered, "Expected serious→injured recovery within 50 attempts"

    def test_dying_not_recovered_by_recover_injuries(self):
        world = World(name="TestWorld", year=1000)
        char = Character(
            name="Dying", age=30, gender="male", race="Human", job="Warrior",
            strength=50, dexterity=50, constitution=50,
            injury_status="dying",
        )
        world.add_character(char)
        sim = Simulator(world, events_per_year=0, seed=1)
        sim._recover_injuries()
        assert char.injury_status == "dying"
