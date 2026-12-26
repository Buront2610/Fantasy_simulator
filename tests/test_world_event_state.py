from __future__ import annotations

import pytest

from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world import World
from fantasy_simulator.world_event.state import (
    apply_event_impact_to_location,
    append_canonical_event_record,
)


def _clamp(value: int) -> int:
    return max(0, min(100, int(value)))


def test_apply_event_impact_to_location_updates_all_battle_fields() -> None:
    world = World()
    loc = world.get_location_by_id("loc_thornwood")
    before = {
        "safety": loc.safety,
        "mood": loc.mood,
        "danger": loc.danger,
        "rumor_heat": loc.rumor_heat,
    }

    impacts = apply_event_impact_to_location(
        kind="battle",
        location_id="loc_thornwood",
        location_index=world._location_id_index,
        clamp_state=_clamp,
    )

    assert impacts
    assert loc.safety == before["safety"] - 2
    assert loc.mood == before["mood"] - 3
    assert loc.danger == before["danger"] + 3
    assert loc.rumor_heat == before["rumor_heat"] + 5


def test_world_record_event_revalidates_mutated_record_payload_without_side_effects() -> None:
    world = World()
    loc = world.get_location_by_id("loc_thornwood")
    record = WorldEventRecord(record_id="bad_payload", kind="battle", year=1000, location_id=loc.id)
    record.tags.append(123)

    with pytest.raises(ValueError, match="tags must be a list of strings"):
        world.record_event(record)

    assert world.event_records == []
    assert loc.recent_event_ids == []


def test_world_record_event_stores_canonical_copy_of_mutable_payloads() -> None:
    world = World()
    record = WorldEventRecord(
        record_id="mutable_payload",
        kind="battle",
        year=1000,
        location_id="loc_thornwood",
        secondary_actor_ids=["char_1"],
        tags=["tag_1"],
        impacts=[{"target_type": "route", "target_id": "route_1"}],
    )

    stored = world.record_event(record)
    record.secondary_actor_ids.append("char_2")
    record.tags.append("tag_2")
    record.impacts[0]["target_id"] = "mutated"

    assert stored is world.event_records[-1]
    assert stored is not record
    assert stored.secondary_actor_ids == ["char_1"]
    assert stored.tags == ["tag_1"]
    assert stored.impacts == [{"target_type": "route", "target_id": "route_1"}]


def test_apply_event_impact_to_location_ignores_unknown_location() -> None:
    world = World()

    impacts = apply_event_impact_to_location(
        kind="battle",
        location_id="missing",
        location_index=world._location_id_index,
        clamp_state=_clamp,
    )

    assert impacts == []


def test_apply_event_impact_to_location_unknown_kind_is_noop() -> None:
    world = World()
    loc = world.get_location_by_id("loc_thornwood")
    before = (loc.safety, loc.mood, loc.danger, loc.rumor_heat)

    impacts = apply_event_impact_to_location(
        kind="unknown_kind",
        location_id="loc_thornwood",
        location_index=world._location_id_index,
        clamp_state=_clamp,
    )

    assert impacts == []
    assert (loc.safety, loc.mood, loc.danger, loc.rumor_heat) == before


def test_apply_event_impact_to_location_clamps_low_and_high_bounds() -> None:
    world = World()
    loc = world.get_location_by_id("loc_thornwood")
    loc.safety = 1
    loc.mood = 1
    loc.danger = 99
    loc.rumor_heat = 99

    apply_event_impact_to_location(
        kind="battle",
        location_id="loc_thornwood",
        location_index=world._location_id_index,
        clamp_state=_clamp,
    )

    assert loc.safety == 0
    assert loc.mood == 0
    assert loc.danger == 100
    assert loc.rumor_heat == 100


def test_append_canonical_event_record_prunes_records_and_indexes() -> None:
    world = World()
    max_records = 2

    r1 = WorldEventRecord(record_id="r1", kind="battle", year=1000, location_id="loc_thornwood")
    r2 = WorldEventRecord(record_id="r2", kind="battle", year=1000, location_id="loc_thornwood")
    r3 = WorldEventRecord(record_id="r3", kind="battle", year=1000, location_id="loc_thornwood")

    stored = append_canonical_event_record(
        record=r1,
        event_records=world.event_records,
        location_index=world._location_id_index,
        grid=world.grid,
        max_event_records=max_records,
    )
    append_canonical_event_record(
        record=r2,
        event_records=world.event_records,
        location_index=world._location_id_index,
        grid=world.grid,
        max_event_records=max_records,
    )
    append_canonical_event_record(
        record=r3,
        event_records=world.event_records,
        location_index=world._location_id_index,
        grid=world.grid,
        max_event_records=max_records,
    )

    assert stored.record_id == "r1"
    assert [record.record_id for record in world.event_records] == ["r2", "r3"]
    recent_ids = world.get_location_by_id("loc_thornwood").recent_event_ids
    assert recent_ids == ["r2", "r3"]


def test_append_canonical_event_record_normalizes_invalid_location_id() -> None:
    world = World()
    record = WorldEventRecord(
        record_id="r1",
        kind="battle",
        year=1000,
        location_id="invalid",
        secondary_actor_ids=["c1"],
        tags=["t1"],
        impacts=[{"k": "v"}],
    )

    stored = append_canonical_event_record(
        record=record,
        event_records=world.event_records,
        location_index=world._location_id_index,
        grid=world.grid,
        max_event_records=world.MAX_EVENT_RECORDS,
    )

    assert stored.location_id is None
    assert record.location_id == "invalid"
    assert world.event_records[-1].location_id is None
    assert stored is not record

    record.secondary_actor_ids.append("c2")
    record.tags.append("t2")
    record.impacts[0]["k"] = "mutated"

    assert world.event_records[-1].secondary_actor_ids == ["c1"]
    assert world.event_records[-1].tags == ["t1"]
    assert world.event_records[-1].impacts == [{"k": "v"}]


def test_append_canonical_event_record_keeps_identity_when_location_is_none() -> None:
    world = World()
    record = WorldEventRecord(record_id="r1", kind="battle", year=1000, location_id=None)

    stored = append_canonical_event_record(
        record=record,
        event_records=world.event_records,
        location_index=world._location_id_index,
        grid=world.grid,
        max_event_records=world.MAX_EVENT_RECORDS,
    )

    assert stored is record


def test_direct_id_edit_after_append_keeps_collision_check_current() -> None:
    world = World()
    first = world.record_event(WorldEventRecord(record_id="old", kind="battle"))
    first.record_id = "taken"
    with pytest.raises(ValueError, match="Duplicate event record ID"):
        world.record_event(WorldEventRecord(record_id="taken", kind="journey"))
    assert world.event_records == [first]
    second = world.record_event(WorldEventRecord(record_id="old", kind="journey"))
    assert world.get_event_by_id("taken") is first
    assert world.get_event_by_id("old") is second


def test_duplicate_history_cannot_be_extended_or_serialized_after_direct_edit() -> None:
    world = World()
    world.record_event(WorldEventRecord(record_id="a", kind="battle"))
    world.record_event(WorldEventRecord(record_id="b", kind="meeting")).record_id = "a"
    with pytest.raises(ValueError, match="Duplicate event record ID"):
        world.to_dict()
    with pytest.raises(ValueError, match="Duplicate event record ID"):
        world.record_event(WorldEventRecord(record_id="c", kind="journey"))
    assert len(world.event_records) == 2


@pytest.mark.parametrize("bad_id", [None, "", "   "])
def test_invalid_event_identity_cannot_be_saved_or_invented_on_load(bad_id: str | None) -> None:
    world = World()
    record = world.record_event(WorldEventRecord(record_id="valid", kind="meeting"))
    payload = world.to_dict()
    if bad_id is None:
        del payload["event_records"][0]["record_id"]
    else:
        payload["event_records"][0]["record_id"] = bad_id
    with pytest.raises(ValueError, match="record_id"):
        World.from_dict(payload)
    record.record_id = bad_id  # type: ignore[assignment]
    with pytest.raises(ValueError, match="record_id"):
        world.to_dict()


def test_append_canonical_event_record_rejects_duplicate_record_id() -> None:
    world = World()
    first = WorldEventRecord(record_id="r1", kind="battle", year=1000, location_id="loc_thornwood")
    duplicate = WorldEventRecord(record_id="r1", kind="journey", year=1000, location_id="loc_thornwood")

    append_canonical_event_record(
        record=first,
        event_records=world.event_records,
        location_index=world._location_id_index,
        grid=world.grid,
        max_event_records=world.MAX_EVENT_RECORDS,
    )

    with pytest.raises(ValueError, match="Duplicate event record ID"):
        append_canonical_event_record(
            record=duplicate,
            event_records=world.event_records,
            location_index=world._location_id_index,
            grid=world.grid,
            max_event_records=world.MAX_EVENT_RECORDS,
        )


def test_apply_event_impact_fails_fast_on_invalid_rule_attribute() -> None:
    world = World()
    from fantasy_simulator.world_event import state as wes

    custom_rules = wes.clone_default_event_impact_rules()
    custom_rules["broken_kind"] = {"unknown_attr": 1}
    try:
        with pytest.raises(ValueError, match="Unsupported impact attribute"):
            apply_event_impact_to_location(
                kind="broken_kind",
                location_id="loc_thornwood",
                location_index=world._location_id_index,
                clamp_state=_clamp,
                impact_rules=custom_rules,
            )
    finally:
        custom_rules.pop("broken_kind", None)


def test_apply_event_impact_fails_fast_on_invalid_rule_delta_type() -> None:
    world = World()
    from fantasy_simulator.world_event import state as wes

    custom_rules = wes.clone_default_event_impact_rules()
    custom_rules["broken_kind"] = {"danger": "1"}
    try:
        with pytest.raises(ValueError, match="Unsupported impact delta type"):
            apply_event_impact_to_location(
                kind="broken_kind",
                location_id="loc_thornwood",
                location_index=world._location_id_index,
                clamp_state=_clamp,
                impact_rules=custom_rules,
            )
    finally:
        custom_rules.pop("broken_kind", None)
