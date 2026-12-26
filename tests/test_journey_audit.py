"""Measurement must neither reserve people nor change simulation outcomes."""

from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_objectives import try_start_rescue
from fantasy_simulator.ui.screen_simulation import _build_default_world
from scripts.journey_audit import JourneyObserver, _first_pause, aggregate, family_days, measure
from scripts.lifecycle_audit import _build


def test_family_opportunity_is_per_person_not_per_pair():
    a, b, c = _build_default_world(3, 7).characters
    people = {actor.char_id: actor for actor in (a, b, c)}
    a.location_id = b.location_id = c.location_id
    a.spouse_id = b.char_id
    b.spouse_id = a.char_id
    c.add_relation_tag(a.char_id, "parent")
    c.add_relation_tag(b.char_id, "parent")
    assert family_days(people) == (3, 3)
    a.active_adventure_id = "away"
    assert family_days(people) == (3, 2)
    b.active_adventure_id = "away"
    assert family_days(people) == (3, 0)
    assert family_days({c.char_id: c}) == (0, 0)


def test_observing_and_pausing_preserve_the_entire_simulation():
    sim = JourneyObserver(7)
    control = Simulator(_build_default_world(12, 7), seed=1007, events_per_year=8, adventure_steps_per_year=3,
                        world_changes_per_year=1)
    first = _first_pause(sim, 2)
    for _ in range(2):
        control.advance_years(1)
    assert sim.to_dict() == control.to_dict()
    assert sum(sim.concurrency.values()) == sim.elapsed_days
    if first:
        assert first["estimated"] and first["reason"] and first["deadline"] is not None


def test_both_audits_keep_counting_autonomous_rescues_without_recording_a_player_order():
    for sim in (JourneyObserver(7), _build(7, 80)):
        leader, patient = sim.world.characters[:2]
        patient.residence_location_id = next(site for site in sim.world.location_ids if site != leader.location_id)
        patient.location_id = leader.location_id
        patient.injury_status = "serious"
        assert try_start_rescue(sim, [leader])
        assert "player_action" not in sim.world.event_records[-1].render_params
        if isinstance(sim, JourneyObserver):
            assert sim.totals["rescue_starts"] == 1
        else:
            assert sim.counts["leader"] == 1


def test_cli_age_comparison_counts_the_legacy_infant_expedition_at_departure():
    legacy = measure(49, 20, legacy_ages=True)
    current = measure(49, 20)
    assert legacy["totals"]["below_maturity_leader"] > 0
    assert not any(k.startswith("below_maturity_") for k in current["totals"])
    assert all(row["roundtrip"] for row in (legacy, current))


def test_pooled_counts_use_the_number_of_observed_days():
    row = measure(14, 1)
    result = aggregate([row])
    assert result["roundtrips"] == 1
    assert result["totals"]["can_start"] == 1
    assert row["legacy_ages"] is False
    assert not any(k.startswith("below_maturity_") for k in row["totals"])
    assert result["totals"]["days"] == sum(row["concurrency"].values()) == 360
    assert result["totals"]["family_together_days"] <= result["totals"]["family_eligible_days"]
    assert result["totals"]["critical_days"] <= result["totals"]["injury_days"]
