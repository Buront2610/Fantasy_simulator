from __future__ import annotations

from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_event.index import EventHistoryIndex
from fantasy_simulator.world_event.queries import (
    event_causes,
    events_caused_by,
    events_by_actor,
    events_by_kind,
    events_by_location,
    events_by_month,
    events_by_year,
)


def test_recent_evidence_lookups_keep_order_and_see_direct_edits() -> None:
    from fantasy_simulator.world_event.queries import recent_record, recent_records

    a = WorldEventRecord(record_id="a", kind="battle")
    b = WorldEventRecord(record_id="b", kind="journey")
    records = [a, b]
    assert recent_records(records, []) == []
    assert recent_records(records, ["b", "a", "gone", "a"]) == [b, a, a]
    b.record_id = "new"
    assert recent_record(records, "new") is b
    assert recent_record(records, "b") is None
    assert recent_records(records, ["b", "new"]) == [b]


def test_event_query_helpers_return_index_snapshots() -> None:
    event_index = EventHistoryIndex()
    records = [
        WorldEventRecord(
            record_id="r1",
            kind="battle",
            year=1001,
            month=2,
            location_id="loc_one",
            primary_actor_id="char_one",
        ),
        WorldEventRecord(
            record_id="r2",
            kind="journey",
            year=1001,
            month=3,
            location_id="loc_two",
            primary_actor_id="char_two",
            secondary_actor_ids=["char_one"],
        ),
    ]

    assert events_by_location(event_index, records, "loc_one") == [records[0]]
    assert events_by_actor(event_index, records, "char_one") == records
    assert events_by_year(event_index, records, 1001) == records
    assert events_by_month(event_index, records, 1001, 3) == [records[1]]
    assert events_by_kind(event_index, records, "battle") == [records[0]]


def test_query_cache_tracks_replacements_and_only_the_current_location_references() -> None:
    index = EventHistoryIndex()
    initial = WorldEventRecord(record_id="id", description="old", kind="meeting")
    records = [initial]
    assert index.by_record_id(records, "id") is initial
    replacement = WorldEventRecord(record_id="id", description="new", kind="meeting")
    records[0] = replacement
    assert index.by_record_id(records, "id") is replacement
    assert index.by_kind_value(records, "meeting")[0] is replacement
    replacement.impacts = [{"target_type": "location", "target_id": "ridge"}]
    replacement.render_params["endpoint_location_ids"] = ["pass"]
    assert index.by_location_id(records, "ridge") == records
    assert index.by_location_id(records, "pass") == records
    replacement.impacts[0]["target_id"] = "valley"
    replacement.render_params["endpoint_location_ids"].clear()
    assert index.by_location_id(records, "ridge") == []
    assert index.by_location_id(records, "pass") == []
    assert index.by_location_id(records, "valley") == records


def test_location_queries_include_record_location_metadata() -> None:
    event_index = EventHistoryIndex()
    records = [
        WorldEventRecord(
            record_id="route_blocked",
            kind="route_blocked",
            year=1001,
            month=2,
            location_id="loc_alpha",
            render_params={
                "from_location_id": "loc_alpha",
                "to_location_id": "loc_bravo",
                "endpoint_location_ids": ["loc_alpha", "loc_bravo"],
            },
            tags=["location:loc_alpha", "location:loc_bravo"],
        ),
    ]

    assert events_by_location(event_index, records, "loc_alpha") == records
    assert events_by_location(event_index, records, "loc_bravo") == records


def test_location_query_index_rebuilds_after_metadata_mutation() -> None:
    event_index = EventHistoryIndex()
    record = WorldEventRecord(
        record_id="route_blocked",
        kind="route_blocked",
        year=1001,
        month=2,
        location_id="loc_alpha",
        render_params={"to_location_id": "loc_bravo"},
    )
    records = [record]
    assert events_by_location(event_index, records, "loc_bravo") == records

    record.render_params["to_location_id"] = "loc_charlie"

    assert events_by_location(event_index, records, "loc_bravo") == []
    assert events_by_location(event_index, records, "loc_charlie") == records


def test_causal_query_helpers_return_direct_causes_and_effects() -> None:
    event_index = EventHistoryIndex()
    cause = WorldEventRecord(record_id="cause", kind="war_declared")
    effect = WorldEventRecord(record_id="effect", kind="war_battle", cause_event_ids=["cause"])
    unrelated = WorldEventRecord(record_id="unrelated", kind="meeting")
    records = [cause, effect, unrelated]

    assert event_causes(event_index, records, "effect") == [cause]
    assert event_causes(event_index, records, "missing") == []
    assert events_caused_by(records, "cause") == [effect]
    assert events_caused_by(records, "missing") == []


def test_clearing_history_after_an_append_cannot_revive_a_previous_index() -> None:
    from fantasy_simulator.world import World

    world = World()
    world.record_event(WorldEventRecord(record_id="old", kind="meeting"))
    assert world.get_events_by_kind("meeting") == world.event_records
    world._event_index.ensure_current(world.event_records)
    world.record_event(WorldEventRecord(record_id="new", kind="journey"))
    world.event_records.clear()

    assert world.get_event_by_id("old") is None
    assert world.get_events_by_kind("meeting") == []
    world._event_index.ensure_current(world.event_records)
    assert world._event_index.by_id == {}
    assert world._event_index.record_ids == set()
    world.record_event(WorldEventRecord(record_id="old", kind="journey"))
    assert world.get_event_by_id("old") is world.event_records[0]


def test_multiple_causes_follow_reference_order_and_live_object_identity() -> None:
    index = EventHistoryIndex()
    first = WorldEventRecord(record_id="a", kind="meeting")
    second = WorldEventRecord(record_id="b", kind="journey")
    effect = WorldEventRecord(record_id="end", kind="battle", cause_event_ids=["b", "missing", "a"])
    records = [first, second, effect]
    assert event_causes(index, records, "end") == [second, first]

    replacement = WorldEventRecord(record_id="b", kind="journey")
    records[1] = replacement
    assert event_causes(index, records, "end")[0] is replacement
    first.record_id = "new"
    assert event_causes(index, records, "end") == [replacement]
    effect.cause_event_ids[:] = ["new", "b"]
    assert event_causes(index, records, "end") == [first, replacement]
