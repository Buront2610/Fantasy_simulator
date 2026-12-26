"""Critical care and fatalities follow the patient and have a real history."""

import random

import pytest

from fantasy_simulator.character import Character
from fantasy_simulator.events import EventSystem
from fantasy_simulator.i18n import use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_event.rendering import render_event_record
from tests.test_adventure_routes import expedition  # noqa: F401


def _person(name, mission=None):
    return Character(name, 25, "Male", "Human", "Warrior", char_id=name, location_id="home",
                     residence_location_id="home", active_adventure_id=mission)


@pytest.mark.parametrize("companion", [False, True])
def test_on_the_road_only_a_fellow_traveller_can_help(expedition, companion):  # noqa: F811
    sim, run, patient = expedition
    patient.injury_status = "dying"
    sim.world.add_character(_person("Resident"))
    if companion:
        helper = _person("Helper", run.adventure_id)
        sim.world.add_character(helper)
        run.member_ids.append(helper.char_id)
    sim.rng.seed(31)
    with use_locale("ja"):
        sim._resolve_dying_characters(year_fraction=1)
    assert patient.injury_status == "serious"
    restored = Simulator.from_dict(sim.to_dict())
    world = restored.world
    event = world.get_events_by_kind("dying_rescued")[-1]
    assert event.location_id is None and not event.impacts
    assert event.render_params["from_location_id"] == "home"
    assert event.render_params["to_location_id"] == "waypoint"
    assert event.render_params["adventure_id"] == run.adventure_id
    assert "Resident" not in event.description
    assert not patient.has_relation_tag("Resident", "savior")
    english = render_event_record(event, world=world, locale="en")
    assert "on the road" in english
    if companion:
        assert event.secondary_actor_ids == ["Helper"]
        assert patient.has_relation_tag("Helper", "savior")
        assert "Helper" in english
    else:
        assert not event.secondary_actor_ids


def test_no_departure_site_safety_bonus_in_transit(expedition):  # noqa: F811
    sim, run, patient = expedition
    patient.injury_status = "dying"
    patient.constitution = 50
    sim.world.get_location_by_id("home").safety = 100
    sim.world.add_character(_person("Resident"))
    # First draw is 0.324. The unaided threshold is 0.25, site + bystander would give 0.55.
    sim.rng.seed(7)
    sim._resolve_dying_characters(year_fraction=1)
    assert not patient.alive
    assert run.outcome == "death"
    restored = Simulator.from_dict(sim.to_dict())
    event = restored.world.get_events_by_kind("death")[-1]
    assert event.render_params["cause_key"] == "death_cause_in_transit"
    assert event.record_id in restored.world.get_adventure_by_id(run.adventure_id).related_event_ids
    assert event.location_id is None and not event.impacts
    assert event.render_params["from_location_id"] == "home"
    assert event.render_params["to_location_id"] == "waypoint"
    assert restored.world.get_location_by_id("home").memorial_ids
    assert "Waypoint" in restored.world.get_location_by_id("home").live_traces[-1]["text"]
    assert not restored.world.get_location_by_id("dungeon").memorial_ids


@pytest.mark.parametrize("cause,key,status", [
    ("battle", "loser_injury_status", "dying"),
    ("condition_worsened", "status_key", "injury_status_dying"),
    ("adventure_injured", "injury_status", "dying"),
])
@pytest.mark.parametrize("survived", [False, True])
def test_link_only_the_latest_critical_injury_to_the_outcome(expedition, cause, key, status, survived):  # noqa: F811
    sim, run, patient = expedition
    patient.injury_status = "dying"
    actor = _person("Opponent")
    sim.world.add_character(actor)
    record = sim._record_world_event(
        "harm", kind=cause, primary_actor_id=actor.char_id if cause == "battle" else patient.char_id,
        secondary_actor_ids=[patient.char_id] if cause == "battle" else [], render_params={key: status},
    )
    sim._record_world_event("different patient", kind="battle", primary_actor_id=patient.char_id,
                            secondary_actor_ids=[actor.char_id], render_params={"loser_injury_status": "dying"})
    sim.rng.seed(31 if survived else 0)
    sim._resolve_dying_characters(year_fraction=1)
    restored = Simulator.from_dict(sim.to_dict())
    result = restored.world.get_events_by_kind("dying_rescued" if survived else "death")[-1]
    assert result.cause_event_ids == [record.record_id]
    assert restored.world.get_event_by_id(record.record_id) is not None
    if survived:
        patient.injury_status = "dying"
        result = EventSystem().event_death(patient, sim.world)
        assert not result.metadata["cause_event_ids"]


def test_fatal_decline_does_not_roll_a_fictional_death_or_attribute_a_past_injury(expedition):  # noqa: F811
    sim, run, _ = expedition
    patient = _person("Resident")
    sim.world.add_character(patient)
    patient.injury_status = "dying"
    for status in ("dying", "serious"):
        sim._record_world_event("harm", kind="condition_worsened", primary_actor_id=patient.char_id,
                                render_params={"status_key": "injury_status_" + status})
    rng = random.Random(2)
    before = rng.getstate()
    result = EventSystem().event_death(patient, sim.world, rng)
    assert rng.getstate() == before
    assert not result.metadata["cause_event_ids"]
    assert result.metadata["render_params"]["cause_key"] == "death_cause_condition"
