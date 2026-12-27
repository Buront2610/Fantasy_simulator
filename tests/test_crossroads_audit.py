"""Exercise the delayed opening with its real note, the road and the interrupted choice."""

from fantasy_simulator.app.crossroads import OPENING_DAYS, opening_repairs
from scripts.crossroads_audit import measure, survey_path


def test_survey_opens_an_alternate_plan_and_the_reader_actually_crosses_it():
    sim = survey_path(("ivo",))
    plan = opening_repairs(sim)[-1]
    assert plan.order.route_id == "route_009"
    row = measure(sim, plan.order.route_id, None)
    assert row["surveys"] == ["ivo"] and row["clues"] == ["close"]
    assert row["dispatch_tick"] == 31
    assert not row["answers"]  # the alternate approach has no decision on this seed
    assert row["private_silver"] == 0
    work, = row["repairs"]
    assert work["route"] == "route_009" and work["witness"] == "ivo"
    assert row["roundtrip"] and row["matched"] and row["continued"]


def test_survey_orders_add_one_day_even_when_there_was_no_pause():
    row = measure(survey_path(("ivo",)), "route_009", None, cautious_work=True)
    plan = row["cautious_work"]
    assert row["survey_id"] and not row["answers"]
    assert plan["opening_day"] == row["forecast"]["opening_days"]["uninterrupted"] + 1
    assert list(plan["home_days"].values()) == [53]
    work, = row["repairs"]
    assert work["day"] == plan["opening_day"] and work["witness"] == "ivo"
    initial_id = row["forecast"]["waiting"][0]["adventure_id"]
    assert row["opening_trips"][initial_id] == {
        "character_id": "ivo", "pending_at_handoff": True, "outcome_after_year": "safe_return",
        "cargo_return_day": 53,
    }
    assert row["later_trips_at_handoff"] == {}
    assert row["roundtrip"] and row["matched"] and row["continued"]


def test_explicit_choice_is_replayed_from_the_paused_original_approach():
    row = measure(survey_path(()), "route_002", "proceed_cautiously")
    answer, = row["answers"]
    assert (answer["actor"], answer["answer"]) == ("mira", "proceed_cautiously")
    assert row["repairs"][0]["day"] == row["forecast"]["opening_days"][answer["answer"]]
    assert row["roundtrip"] and row["matched"] and row["continued"]


def test_handoff_tracks_the_original_work_even_if_mira_has_already_left_again():
    row = measure(survey_path(("tess", "ivo")), "route_001", None)
    assert row["still_away"] == ["mira"]
    trips = row["opening_trips"]
    (first_id, first), = [(key, trip) for key, trip in trips.items() if trip["character_id"] == "mira"]
    assert not first["pending_at_handoff"]
    assert first["outcome_after_year"] == "safe_return"
    assert first["cargo_return_day"] == 30
    (later_id, leader), = row["later_trips_at_handoff"].items()
    assert later_id != first_id and leader == "mira"


def test_even_the_observer_control_advances_and_loads_without_buying_a_repair():
    sim = survey_path(())
    start = sim.elapsed_days
    row = measure(sim, None, None)
    assert sim.elapsed_days == start + OPENING_DAYS + 360
    assert row["private_silver"] == 3
    assert not row["repairs"] and not row["surveys"] and "forecast" not in row
    assert {trip["character_id"] for trip in row["opening_trips"].values()} == {"tess", "ivo"}
    assert all(trip["cargo_return_day"] is None for trip in row["opening_trips"].values())
    assert row["roundtrip"] and row["matched"] and row["continued"]
