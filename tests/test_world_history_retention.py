from __future__ import annotations

from fantasy_simulator.adventure import AdventureRun
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.rumor.models import Rumor
from fantasy_simulator.world import World
from fantasy_simulator.world_history.retention import compact_world_history


def test_history_retention_keeps_required_events_and_prunes_old_noise() -> None:
    world = World()
    world.year = 1100
    location = world.get_location_by_id("loc_aethoria_capital")
    assert location is not None

    noise = [
        WorldEventRecord(record_id=f"old_noise_{index}", kind="meeting", year=1000, severity=1)
        for index in range(8)
    ]
    cause = WorldEventRecord(record_id="old_cause", kind="meeting", year=1000, severity=1)
    marriage = WorldEventRecord(
        record_id="old_marriage",
        kind="marriage",
        year=1001,
        severity=4,
        cause_event_ids=[cause.record_id],
    )
    recent = WorldEventRecord(record_id="recent_training", kind="skill_training", year=1098, severity=1)
    world.event_records = [*noise, cause, marriage, recent]
    location.recent_event_ids = [noise[0].record_id, recent.record_id]

    compact_world_history(world, max_event_records=3, recent_years=5, max_rumor_archive=10)

    retained_ids = {record.record_id for record in world.event_records}
    assert marriage.record_id in retained_ids
    assert cause.record_id in retained_ids
    assert recent.record_id in retained_ids
    assert noise[0].record_id in retained_ids
    assert retained_ids.isdisjoint({record.record_id for record in noise[1:]})
    assert location.recent_event_ids == [noise[0].record_id, recent.record_id]
    assert world._event_index.record_ids == retained_ids


def test_history_retention_keeps_world_arc_related_events_even_when_old() -> None:
    world = World()
    world.year = 1200
    declared = world.apply_war_declaration(
        "stormwatch_wardens",
        "silverbrook_merchant_league",
        location_ids=("loc_aethoria_capital", "loc_silverbrook"),
        year=1000,
    )
    old_noise = [
        WorldEventRecord(record_id=f"old_noise_{index}", kind="meeting", year=1000, severity=1)
        for index in range(8)
    ]
    world.event_records = old_noise + world.event_records

    compact_world_history(world, max_event_records=2, recent_years=5, max_rumor_archive=10)

    assert declared.record_id in {record.record_id for record in world.event_records}


def test_history_retention_keeps_rumor_event_references_even_when_old() -> None:
    world = World()
    world.year = 1200
    source = WorldEventRecord(record_id="old_rumor_source", kind="meeting", year=1000, severity=1)
    related = WorldEventRecord(record_id="old_rumor_related", kind="meeting", year=1000, severity=1)
    archived_source = WorldEventRecord(record_id="old_archived_source", kind="meeting", year=1000, severity=1)
    noise = [
        WorldEventRecord(record_id=f"old_noise_{index}", kind="meeting", year=1000, severity=1)
        for index in range(8)
    ]
    world.event_records = [*noise, source, related, archived_source]
    world.rumors = [
        Rumor(
            id="tracked-rumor",
            source_event_id=source.record_id,
            related_event_ids=[related.record_id],
            tracked=True,
        )
    ]
    world.rumor_archive = [
        Rumor(id="archived-rumor", source_event_id=archived_source.record_id, tracked=True)
    ]

    compact_world_history(world, max_event_records=1, recent_years=5, max_rumor_archive=10)

    assert world.get_event_by_id(source.record_id) is not None
    assert world.get_event_by_id(related.record_id) is not None
    assert world.get_event_by_id(archived_source.record_id) is not None


def test_history_retention_bounds_rumor_archive_and_prefers_tracked_recent_rumors() -> None:
    world = World()
    world.rumor_archive = [
        Rumor(id="old", year_created=1000, created_absolute_day=1, tracked=False),
        Rumor(id="tracked", year_created=1000, created_absolute_day=2, tracked=True),
        Rumor(id="recent", year_created=1100, created_absolute_day=3, tracked=False),
        Rumor(id="newest", year_created=1101, created_absolute_day=4, tracked=False),
    ]

    compact_world_history(world, max_event_records=10, recent_years=5, max_rumor_archive=2)

    assert [rumor.id for rumor in world.rumor_archive] == ["tracked", "newest"]


def test_completed_adventure_retention_prunes_old_runs_and_old_event_references() -> None:
    world = World()
    world.year = 1300
    old_runs = [
        AdventureRun(
            character_id=f"char_{index}",
            character_name=f"Hero {index}",
            origin="loc_aethoria_capital",
            destination="loc_silverbrook",
            year_started=1000 + index,
            adventure_id=f"old_{index}",
            state="resolved",
            outcome="safe_return",
            resolution_year=1000 + index,
            summary_log=[f"summary {step}" for step in range(30)],
            detail_log=[f"detail {step}" for step in range(30)],
            related_event_ids=[f"old_event_{index}_{step}" for step in range(10)],
            combat_logs=[{"combat_log": [{"round_number": step}]} for step in range(5)],
        )
        for index in range(6)
    ]
    recent_death = AdventureRun(
        character_id="char_recent",
        character_name="Recent Hero",
        origin="loc_aethoria_capital",
        destination="loc_silverbrook",
        year_started=1298,
        adventure_id="recent_death",
        state="resolved",
        outcome="death",
        resolution_year=1299,
        related_event_ids=["recent_event"],
    )
    world.completed_adventures = [*old_runs, recent_death]
    world.event_records = [
        WorldEventRecord(record_id=f"old_event_{index}_{step}", kind="adventure_step", year=1000, severity=1)
        for index in range(6)
        for step in range(10)
    ] + [
        WorldEventRecord(record_id="recent_event", kind="adventure_death", year=1299, severity=5),
        WorldEventRecord(record_id="recent_noise", kind="meeting", year=1299, severity=1),
    ]

    compact_world_history(
        world,
        max_event_records=12,
        recent_years=5,
        max_rumor_archive=10,
        max_completed_adventures=3,
        completed_adventure_recent_years=20,
    )

    assert len(world.completed_adventures) == 3
    assert "recent_death" in {run.adventure_id for run in world.completed_adventures}
    for run in world.completed_adventures:
        if run.adventure_id.startswith("old_"):
            assert len(run.summary_log) == 12
            assert len(run.detail_log) == 12
            assert len(run.related_event_ids) == 4
            assert len(run.combat_logs) == 2
    retained_event_ids = {record.record_id for record in world.event_records}
    assert "recent_event" in retained_event_ids
    assert len(retained_event_ids) <= 12


def test_retention_preserves_vital_events_and_limits_cause_chains_without_dangling_edges():
    world = World()
    world.year = 1500
    for i in range(100):
        world.record_event(WorldEventRecord(record_id=f"m{i}", kind="meeting", year=1000 + i,
                                            cause_event_ids=[f"m{i-1}"] if i else []))
    kinds = ("death", "era_shifted", "civilization_phase_drifted", "terrain_cell_mutated")
    for kind in kinds:
        world.record_event(WorldEventRecord(record_id=kind, kind=kind, year=1100, cause_event_ids=["m99"]))
    original = world.get_event_by_id("m99")
    compact_world_history(world, max_event_records=1, recent_years=5)
    assert [row.record_id for row in world.event_records] == ["m99", *kinds]
    assert original.cause_event_ids == ["m98"]  # A transaction snapshot is never mutated.
    boundary = world.get_event_by_id("m99")
    assert not boundary.cause_event_ids
    assert boundary.render_params["archived_cause_event_ids"] == ["m98"]
    assert world.get_event_causes("death") == [boundary]
    assert WorldEventRecord.from_dict(boundary.to_dict()) == boundary


def test_overflow_protects_new_receipt_even_when_all_older_records_are_required():
    world = World()
    world.MAX_EVENT_RECORDS = 1
    world.record_event(WorldEventRecord(record_id="old", kind="death"))
    world.record_event(WorldEventRecord(record_id="new", kind="civilization_phase_drifted"))
    world.record_event(WorldEventRecord(record_id="optional", kind="meeting"))
    world.record_event(WorldEventRecord(record_id="last", kind="meeting"))
    assert [row.record_id for row in world.event_records] == ["old", "new", "last"]
    assert world.get_event_by_id("optional") is None
    assert world._event_index.record_ids == {"old", "new", "last"}


def test_emergency_overflow_refills_each_affected_location_just_like_reload():
    world = World()
    world.MAX_EVENT_RECORDS = 13
    sites = list(world.grid.values())[:2]
    for i in range(13):
        world.record_event(WorldEventRecord(
            record_id=f"m{i}", kind="era_shifted" if i == 0 else "meeting", year=1000,
            location_id=sites[0].id, render_params={"endpoint_location_ids": [site.id for site in sites]},
        ))
    assert all(site.recent_event_ids == [f"m{i}" for i in range(1, 13)] for site in sites)
    # The oldest is required. Evict the second, which is still visible in both lists.
    world.record_event(WorldEventRecord(record_id="other", kind="meeting", year=1001))
    assert world.get_event_by_id("m1") is None
    expected = ["m0", *[f"m{i}" for i in range(2, 13)]]
    assert all(site.recent_event_ids == expected for site in sites)
    world.rebuild_recent_event_ids()
    assert all(site.recent_event_ids == expected for site in sites)
