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
    assert row["roundtrip"] and row["matched"] and row["continued"]


def test_explicit_choice_is_replayed_from_the_paused_original_approach():
    row = measure(survey_path(()), "route_002", "proceed_cautiously")
    answer, = row["answers"]
    assert (answer["actor"], answer["answer"]) == ("mira", "proceed_cautiously")
    assert row["repairs"][0]["day"] == row["forecast"]["opening_days"][answer["answer"]]
    assert row["roundtrip"] and row["matched"] and row["continued"]


def test_even_the_observer_control_advances_and_loads_without_buying_a_repair():
    sim = survey_path(())
    start = sim.elapsed_days
    row = measure(sim, None, None)
    assert sim.elapsed_days == start + OPENING_DAYS + 360
    assert row["private_silver"] == 3
    assert not row["repairs"] and not row["surveys"] and "forecast" not in row
    assert row["roundtrip"] and row["matched"] and row["continued"]
