"""
Tests for the structured relationship system (design §7.4).

Covers:
- Relation tag CRUD operations
- Tag assignment during events (battle → rival, meeting → friend, marriage → spouse)
- Serialization round-trip
- Tag-based narrative differentiation
"""
import random

import pytest

from fantasy_simulator.character import Character
from fantasy_simulator.world_event.causality import pair_cause_event_ids
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.events import EventSystem
from fantasy_simulator.world import World


@pytest.fixture
def world():
    return World(name="TestWorld", year=1000)


@pytest.fixture
def event_system():
    return EventSystem()


def _make_char(name="Test", **kwargs):
    defaults = dict(
        age=25, gender="male", race="Human", job="Warrior",
        strength=50, intelligence=50, dexterity=50,
        wisdom=50, charisma=50, constitution=50,
        char_id=name.lower()[:8],
    )
    defaults.update(kwargs)
    return Character(name=name, **defaults)


class TestRelationTagBasics:
    """Emily Short: Relation tags must be robust and idempotent."""

    def test_add_tag(self):
        char = _make_char()
        char.add_relation_tag("other_id", "friend")
        assert char.has_relation_tag("other_id", "friend")

    def test_add_tag_idempotent(self):
        char = _make_char()
        char.add_relation_tag("other_id", "friend")
        char.add_relation_tag("other_id", "friend")
        assert char.get_relation_tags("other_id") == ["friend"]

    def test_multiple_tags(self):
        char = _make_char()
        char.add_relation_tag("other_id", "friend")
        char.add_relation_tag("other_id", "savior")
        tags = char.get_relation_tags("other_id")
        assert "friend" in tags
        assert "savior" in tags
        assert len(tags) == 2

    def test_no_tags_returns_empty(self):
        char = _make_char()
        assert char.get_relation_tags("unknown") == []
        assert char.has_relation_tag("unknown", "friend") is False


class TestRelationTagSerialization:
    """Bob Nystrom: Serialization must preserve relation tags."""

    def test_round_trip(self):
        char = _make_char()
        char.add_relation_tag("abc123", "friend")
        char.add_relation_tag("abc123", "savior")
        char.add_relation_tag("def456", "rival")
        data = char.to_dict()
        restored = Character.from_dict(data)
        assert restored.has_relation_tag("abc123", "friend")
        assert restored.has_relation_tag("abc123", "savior")
        assert restored.has_relation_tag("def456", "rival")

    def test_old_save_without_relation_tags(self):
        """Backward compat: old saves without relation_tags load with empty dict."""
        data = {
            "name": "Old", "age": 30, "gender": "male",
            "race": "Human", "job": "Warrior",
        }
        char = Character.from_dict(data)
        assert char.relation_tags == {}


class TestRelationTagsFromEvents:
    """Tarn Adams: Events should build relationship history through tags."""

    def test_battle_creates_rival_tags(self, world, event_system):
        char1 = _make_char("Fighter1", strength=80, char_id="fight001")
        char2 = _make_char("Fighter2", strength=20, char_id="fight002")
        world.add_character(char1)
        world.add_character(char2)
        rng = random.Random(42)
        event_system.event_battle(char1, char2, world, rng=rng)
        assert char1.has_relation_tag(char2.char_id, "rival")
        assert char2.has_relation_tag(char1.char_id, "rival")

    def test_marriage_creates_spouse_tags(self, world, event_system):
        char1 = _make_char("Bride", age=25, char_id="bride001")
        char2 = _make_char("Groom", age=25, char_id="groom001")
        # Set high mutual affection to trigger marriage
        char1.update_relationship(char2.char_id, 80)
        char2.update_relationship(char1.char_id, 80)
        world.add_character(char1)
        world.add_character(char2)
        rng = random.Random(42)
        result = event_system.event_marriage(char1, char2, world, rng=rng)
        assert result.event_type == "marriage"
        assert char1.has_relation_tag(char2.char_id, "spouse")
        assert char2.has_relation_tag(char1.char_id, "spouse")

    def test_positive_meeting_creates_friend_tags(self, world, event_system):
        char1 = _make_char("Friendly1", char_id="frien001")
        char2 = _make_char("Friendly2", char_id="frien002")
        # Pre-set high affinity so meeting stays positive
        char1.update_relationship(char2.char_id, 60)
        char2.update_relationship(char1.char_id, 60)
        world.add_character(char1)
        world.add_character(char2)
        # Run multiple meetings until friend tag is assigned
        tagged = False
        for seed in range(100):
            rng = random.Random(seed)
            event_system.event_meeting(char1, char2, world, rng=rng)
            if char1.has_relation_tag(char2.char_id, "friend"):
                tagged = True
                break
        assert tagged, "Expected friend tag after positive meetings"

    def test_event_system_defers_source_ids_until_event_is_recorded(self, world, event_system):
        """Canonical relation-tag provenance is attached only when the event is recorded."""
        char1 = _make_char("Fighter1", strength=80, char_id="fight001")
        char2 = _make_char("Fighter2", strength=20, char_id="fight002")
        world.add_character(char1)
        world.add_character(char2)
        rng = random.Random(42)
        event_system.event_battle(char1, char2, world, rng=rng)
        assert char1.relation_tag_sources == {}
        assert char2.relation_tag_sources == {}


class TestRelationTagSources:
    """Design §7.4: Source event tracking for relation tags."""

    def test_source_event_recorded(self):
        char = _make_char()
        char.add_relation_tag("abc123", "friend", source_event_id="evt_001")
        key = "abc123:friend"
        assert key in char.relation_tag_sources
        assert "evt_001" in char.relation_tag_sources[key]

    def test_multiple_sources_same_tag(self):
        char = _make_char()
        char.add_relation_tag("abc123", "friend", source_event_id="evt_001")
        char.add_relation_tag("abc123", "friend", source_event_id="evt_002")
        key = "abc123:friend"
        assert len(char.relation_tag_sources[key]) == 2

    def test_source_idempotent(self):
        char = _make_char()
        char.add_relation_tag("abc123", "friend", source_event_id="evt_001")
        char.add_relation_tag("abc123", "friend", source_event_id="evt_001")
        key = "abc123:friend"
        assert len(char.relation_tag_sources[key]) == 1

    def test_no_source_when_none(self):
        char = _make_char()
        char.add_relation_tag("abc123", "friend")
        assert char.relation_tag_sources == {}

    def test_source_survives_serialization(self):
        char = _make_char()
        char.add_relation_tag("abc123", "rival", source_event_id="evt_battle_01")
        data = char.to_dict()
        restored = Character.from_dict(data)
        key = "abc123:rival"
        assert key in restored.relation_tag_sources
        assert "evt_battle_01" in restored.relation_tag_sources[key]

    def test_pair_cause_event_ids_ignores_pruned_relation_sources(self):
        world = World()
        char1 = _make_char("One", char_id="one")
        char2 = _make_char("Two", char_id="two")
        world.add_character(char1)
        world.add_character(char2)
        world.event_records = [
            WorldEventRecord(
                record_id="evt_kept",
                kind="meeting",
                primary_actor_id=char1.char_id,
                secondary_actor_ids=[char2.char_id],
            )
        ]
        char1.add_relation_tag(char2.char_id, "friend", source_event_id="evt_pruned")
        char2.add_relation_tag(char1.char_id, "friend", source_event_id="evt_kept")

        assert pair_cause_event_ids(world, char1, char2, relation_tags=("friend",)) == ["evt_kept"]


def test_tag_only_tie_stays_distinct_from_explicit_zero_score() -> None:
    char = _make_char()
    char.add_relation_tag("child", "family", source_event_id="birth")
    char.update_relationship("friend", 0)
    char.add_relation_tag("friend", "friend", source_event_id="meeting")
    payload = char.to_dict()

    loaded = Character.from_dict(payload)
    assert loaded.relationships == {"friend": 0}
    assert loaded.get_relationship("child") == 0
    assert loaded.to_dict() == payload


def test_retired_tag_sources_do_not_reappear_when_a_rivalry_restarts(world) -> None:
    from fantasy_simulator.events.relationships import _remove_opposed_relation_tag

    first, second = _make_char("First"), _make_char("Second")
    for record_id in ("old_feud", "reconciliation", "fresh_feud"):
        world.record_event(WorldEventRecord(record_id=record_id, kind="meeting"))
    first.add_relation_tag(second.char_id, "rival", "old_feud")
    _remove_opposed_relation_tag(first, second.char_id, "friend")
    first.add_relation_tag(second.char_id, "friend", "reconciliation")
    assert f"{second.char_id}:rival" not in first.relation_tag_sources

    for actor in (first, Character.from_dict(first.to_dict())):
        _remove_opposed_relation_tag(actor, second.char_id, "rival")
        actor.add_relation_tag(second.char_id, "rival", "fresh_feud")
        assert pair_cause_event_ids(world, actor, second, relation_tags=("rival",)) == ["fresh_feud"]


def test_pair_evidence_keeps_order_and_limit_on_reload_even_for_one_shot_tags(world) -> None:
    first, second = _make_char("First"), _make_char("Second")
    for index in range(5):
        record = world.record_event(WorldEventRecord(record_id=f"e{index}", kind="meeting"))
        second.add_relation_tag(first.char_id, "friend", record.record_id)
    first.add_relation_tag(second.char_id, "friend", "e0")
    for actor in (second, Character.from_dict(second.to_dict())):
        tags = (tag for tag in ("friend", "mentor"))
        assert pair_cause_event_ids(world, first, actor, relation_tags=tags) == ["e0", "e2", "e3"]
        assert pair_cause_event_ids(world, first, actor, relation_tags=("friend",), limit=0) == []
