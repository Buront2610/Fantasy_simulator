"""Source links survive a trim without becoming causal edges."""

from fantasy_simulator.rumor.models import Rumor
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_history.retention import compact_world_history


def event(name, *sources, kind="meeting", causes=()):
    params = {"related_event_ids": list(sources)} if sources else {}
    return WorldEventRecord(record_id=name, kind=kind, year=1000, render_params=params, cause_event_ids=list(causes))


def test_annual_trim_follows_evidence_through_cycles_and_one_hop_of_causes():
    world = World()
    world.year = 1100
    world.event_records = [
        event("origin", "testimony"),
        event("testimony", "origin"),
        event("antecedent"),
        event("archive"),
        event("direct", "archive", causes=["antecedent"]),
        event("birth", "testimony", kind="birth", causes=["direct"]),
        event("noise"),
        event("unreachable-one", "unreachable-two"),
        event("unreachable-two", "unreachable-one"),
    ]
    compact_world_history(world, max_event_records=1)
    assert [row.record_id for row in world.event_records] == ["origin", "testimony", "archive", "direct", "birth"]
    assert not world.get_event_causes("testimony")
    assert [row.record_id for row in world.get_event_causes("birth")] == ["direct"]
    assert world.get_event_by_id("direct").render_params["archived_cause_event_ids"] == ["antecedent"]
    assert World.from_dict(world.to_dict()).get_event_by_id("origin") == world.get_event_by_id("origin")


def test_adding_a_new_record_protects_its_sources_and_discards_other_noise_first():
    world = World()
    world.MAX_EVENT_RECORDS = 3
    for record in [event("origin"), event("noise"), event("copy", "origin"), event("report", "copy")]:
        world.record_event(record)
    assert [row.record_id for row in world.event_records] == ["origin", "copy", "report"]
    world.rumors = [Rumor(id="alert", source_event_id="report")]
    for index in range(3):
        world.record_event(event(f"noise-{index}"))
    assert [row.record_id for row in world.event_records] == ["origin", "copy", "report", "noise-2"]
    assert world.get_event_by_id("noise-1") is None
    assert world.get_event_by_id("report").cause_event_ids == []
    world.rumors.clear()
    for index in range(3, 7):
        world.record_event(event(f"noise-{index}"))
    assert [row.record_id for row in world.event_records] == ["noise-4", "noise-5", "noise-6"]


def test_an_optional_survivor_does_not_leave_an_orphaned_source():
    world = World()
    world.year = 1120
    world.event_records = [event("origin"), event("noise"), event("report", "origin")]
    world.event_records[-1].severity = 4
    compact_world_history(world, max_event_records=1)
    assert [row.record_id for row in world.event_records] == ["origin", "report"]


def test_lowering_limit_evicts_oldest_optional_rows_and_archives_only_pruned_causes():
    world = World()
    before = event("latest", causes=["first", "middle", "third"])
    before.render_params.update(cause_event_id="first", cause_event_ids=list(before.cause_event_ids))
    world.event_records = [
        event("first"), event("birth", kind="birth"), event("middle"), event("third"), event("fourth"), before,
    ]
    site = world.get_location_by_id("loc_thornwood")
    site.recent_event_ids = [row.record_id for row in world.event_records]
    assert world.get_event_by_id("latest") is before

    world.MAX_EVENT_RECORDS = 4
    world.record_event(event("new", causes=["middle"]))
    expected = ["birth", "middle", "latest", "new"]
    assert [row.record_id for row in world.event_records] == expected
    assert world._event_index.record_ids == set(expected)
    assert site.recent_event_ids == expected[:-1]
    after = world.get_event_by_id("latest")
    assert after.cause_event_ids == ["middle"]
    assert after.render_params["archived_cause_event_ids"] == ["first", "third"]
    assert after.render_params["cause_event_ids"] == ["middle"]
    assert "cause_event_id" not in after.render_params
    assert before.cause_event_ids == ["first", "middle", "third"]
    assert before.render_params["cause_event_id"] == "first"


def test_overflow_preserves_site_only_links_in_order_while_refilling_the_tail():
    world = World()
    site = world.get_location_by_id("loc_thornwood")
    world.MAX_EVENT_RECORDS = 13
    for i in range(13):
        row = event(str(i), kind="birth" if i == 0 else "meeting")
        if i != 4:
            row.location_id = site.id
        world.record_event(row)
        if i == 4:
            # A compatibility caller can attach an entry directly to the live site.
            site.recent_event_ids.append(row.record_id)
    assert site.recent_event_ids == [str(i) for i in range(1, 13)]
    world.record_event(event("other"))
    expected = ["0", *[str(i) for i in range(2, 13)]]
    assert site.recent_event_ids == expected

    # Explicit reconstruction still uses only the canonical record locations.
    world.rebuild_recent_event_ids()
    assert site.recent_event_ids == [item for item in expected if item != "4"]


def test_world_change_rollback_restores_trimmed_rows_and_rebuilds_stale_indexes():
    from random import Random

    from fantasy_simulator.world_event.api import WorldChangeRecording

    world = World()
    world.MAX_EVENT_RECORDS = 2
    site = world.get_location_by_id("loc_thornwood")
    first = event("first")
    effect = event("effect", causes=["first"])
    world.event_records = [first, effect]
    site.recent_event_ids = ["first", "effect"]
    assert world.get_event_by_id("first") is first
    # Compatibility edits may replace a row after a read. Its indexes are now stale.
    original = event("origin")
    world.event_records[0] = original
    effect.cause_event_ids = ["origin"]
    site.recent_event_ids[0] = "origin"
    recording = WorldChangeRecording(id_rng=Random(132), absolute_day=7, calendar_key="")
    recorder = world.world_change_event_recorder(recording)
    snapshot = recorder.snapshot()
    new = event("provisional")
    new.location_id = site.id
    ids = []
    for _ in range(2):
        added = recorder.record(new)
        ids.append(added.record_id)
        assert world.get_event_by_id("origin") is None
        assert world.get_event_by_id("effect") is not effect
        assert site.recent_event_ids == ["effect", added.record_id]
        recorder.restore(snapshot)
        assert world._event_index.record_ids == {"origin", "effect"}
        assert world.get_event_by_id("effect") is effect
        assert world.get_event_causes("effect") == [original]
        assert world.get_event_by_id(added.record_id) is None
        assert site.recent_event_ids == ["origin", "effect"]
    assert ids[0] == ids[1]
