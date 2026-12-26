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
