"""Measurements must distinguish a recorded event, each of its texts, and each use of a translation."""

from fantasy_simulator.app.archaeology import study
from fantasy_simulator.app.manuscripts import fetch_translation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_history.retention import compact_world_history
from scripts.chronicle_audit import measure
from tests.test_chronicle_copyists import expedition
from tests.test_chronicle_practice import years
from tests.test_chronicle_word_routes import crossing
from tests.test_language_arrivals import _arrive
from tests.test_regional_dialects import ABBEY, found


def test_a_carrier_leaves_two_market_accounts_but_only_one_older_form():
    sim, _, _ = crossing()
    metrics = measure(sim)
    assert metrics["market_journeys"] == metrics["word_journeys"] == metrics["local_variants"] == 1
    assert metrics["plural_texts"] == 2
    assert metrics["retained_roots"] == {"salt": 1}
    assert sum(metrics["by_frame"].values()) == metrics["originals"]
    assert not metrics["living_by_dialect"] and not metrics["market_translations"]


def test_a_copy_enters_the_counts_on_return_and_is_only_cited_after_research():
    sim, trip, key, _ = expedition()
    fetch_translation(sim, trip)
    sim.advance_until_decision(trip.travel.objective_day)
    assert not measure(sim)["copies_delivered"]
    sim.advance_until_decision(trip.travel.completion_day - trip.travel.objective_day)
    metrics = measure(sim)
    assert metrics["copies_delivered"] == metrics["copies_returned"] == 1
    assert not metrics["studies_citing_copies"]
    study(sim, key, trip.reader)
    metrics = measure(sim)
    assert metrics["studies_citing_copies"] == 1
    assert metrics["market_translations"] == metrics["foreign_after_200"] == 2
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    assert measure(Simulator.from_dict(sim.to_dict())) == metrics


def test_the_living_census_changes_even_when_the_number_of_dialect_texts_does_not():
    sim, _, _, key = found()
    _arrive(sim, 2, 1051, ABBEY, language="khazic")
    years(sim, 1)
    first = measure(sim)
    assert first["dialects"] == first["syntax_shifts"] == first["dialect_texts"] == 1
    assert first["living_by_dialect"][key] == {"speakers": 1, "fluent": 0, "learners": 2}
    years(sim, 14)
    last = measure(sim)
    assert last["dialect_texts"] == 1 and last["dialect_milestones"] == 5
    assert last["living_by_dialect"][key] == {"speakers": 3, "fluent": 3, "learners": 0}
    assert measure(Simulator.from_dict(sim.to_dict())) == last
