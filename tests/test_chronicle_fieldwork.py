"""A researcher must be able to earn, lose, preserve and pass on an actual reading."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.app.archaeology import (
    candidates_for_dig, candidates_for_study, excavation_options, excavate, preview, study,
)
from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.chronicles.archive import BURIAL_YEARS, Archive, Key, citation
from fantasy_simulator.chronicles.threads import references
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_chronicle_writing import _battle


def _game(*, local=True, years=300):
    world = campaign_world(2, 1)
    event = _battle(world)
    world.year += years
    if local:
        for actor, tablet in zip(world.characters, event.tablets):
            actor.location_id = tablet.site_id
            world.mark_location_visited(actor.location_id)
    sim = Simulator(world, seed=1001, events_per_year=0, adventure_steps_per_year=0 if local else 6,
                    world_changes_per_year=0)
    return sim, event, *world.characters


def _reload(sim):
    payload = deepcopy(sim.to_dict())
    other = Simulator.from_dict(payload)
    assert other.to_dict() == payload
    return other


def test_only_aged_undisturbed_local_deposits_can_be_opened_and_only_once(monkeypatch):
    sim, event, a, b = _game(years=BURIAL_YEARS - 1)
    site = a.location_id
    key = Key(event.record_id, site)
    assert not excavation_options(sim, a.char_id)
    sim.world.year += 1
    before = deepcopy(sim.to_dict())
    plan, = excavation_options(sim, a.char_id)
    assert plan.key == key and not plan.travel
    with pytest.raises(ValueError):
        study(sim, key, b.char_id)
    with monkeypatch.context() as patch:
        patch.setattr(sim, "advance_until_decision", lambda n: 0)
        with pytest.raises(ValueError, match="one day"):
            excavate(sim, plan)
    assert sim.to_dict() == before
    find = excavate(sim, plan)
    assert citation(find) == key and find.location_id == site
    assert sim.elapsed_days == 1 and "1000" in render_event_record(find, locale="ja", strict=True)
    assert not find.cause_event_ids and "defeat" not in find.description
    with pytest.raises(ValueError):
        excavate(sim, plan)
    assert sim.elapsed_days == 1 and not excavation_options(sim, a.char_id)


def test_site_and_reader_lists_quote_the_same_plans_as_individual_requests_without_authorizing_stale_plans():
    sim, event, a, b = _game()
    plan, = excavation_options(sim, a.char_id)
    assert candidates_for_dig(sim, plan.key) == [(a, plan)]
    excavate(sim, plan)
    assert not candidates_for_dig(sim, plan.key)
    with pytest.raises(ValueError, match="Unavailable excavation"):
        excavate(sim, plan)
    before = deepcopy(sim.to_dict())
    readings = candidates_for_study(sim, plan.key)
    assert [actor.char_id for actor, _, _ in readings] == [a.char_id, b.char_id]
    for actor, area, reading in readings:
        assert area == actor.location_id
        assert reading == preview(sim, plan.key, actor.char_id)
    assert before == sim.to_dict()

    sim, event, *_ = _game(local=False)
    for item in event.tablets:
        key = Key(event.record_id, item.site_id)
        quotes = [(actor, offer) for actor in sim.world.characters
                  for offer in excavation_options(sim, actor.char_id) if offer.key == key]
        assert quotes and quotes == candidates_for_dig(sim, key)
    excavate(sim, quotes[0][1])
    assert not candidates_for_dig(sim, key)
    sim.advance_until_decision(90)
    assert sim.get_pending_adventure_choices()
    assert not candidates_for_dig(sim, Key(event.record_id, event.tablets[0].site_id))
    assert not candidates_for_study(sim, plan.key)


def test_decode_word_by_word_refute_a_reading_then_use_a_parallel_text_and_inherited_words():
    sim, event, a, b = _game()
    other = _battle(sim.world)
    a, b = a.char_id, b.char_id
    key = citation(excavate(sim, excavation_options(sim, a)[0]))
    assert key.source_id == event.record_id
    before = deepcopy(sim.to_dict())
    reading = preview(sim, key, a)
    assert reading.method == "trace" and len(reading.unknown) == 2 and "defeat" not in reading.gloss("en")
    with pytest.raises(ValueError):
        study(sim, key, a, "bad guess")
    assert sim.to_dict() == before
    first = study(sim, key, a)
    assert "defeat" in preview(sim, key, b).gloss("en")
    second = study(sim, key, b)
    assert second.location_id != first.location_id and first.record_id in second.cause_event_ids
    roles = preview(sim, key, b)
    assert roles.method == "roles" and roles.order == "VOS"
    assert roles.choices == ("Thorkazdum", "Sairiel", "Thelbryn")
    wrong = study(sim, key, b, roles.choices[0])
    assert wrong.render_params["chronicle"]["method"] == "reject"
    assert key not in Archive.current(sim.world).published
    sim = _reload(sim)
    assert roles.choices[0] not in preview(sim, key, a).choices
    with pytest.raises(ValueError):
        study(sim, key, a, roles.choices[0])
    published = study(sim, key, a, "Thelbryn")
    assert event.record_id in published.cause_event_ids and sim.elapsed_days == 5
    with pytest.raises(ValueError):
        study(sim, key, a)
    enemy = citation(excavate(sim, excavation_options(sim, b)[0]))
    assert preview(sim, enemy, a).method == "fluent"  # the first scholar speaks Khazic
    comparison = preview(sim, enemy, b)
    assert comparison.method == "parallel" and comparison.answer == "Thorkazdum"
    assert "敗れた" in comparison.text.translation("ja")
    assert published.record_id in study(sim, enemy, b).cause_event_ids
    sim.world.year += BURIAL_YEARS
    new_key = citation(excavate(sim, excavation_options(sim, a)[0]))
    assert new_key.source_id == other.record_id
    inherited = preview(sim, new_key, b)
    assert inherited.method == "pattern" and first.record_id in inherited.citations
    study(sim, new_key, b)
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    library = Archive.current(_reload(sim).world)
    assert len(library.published) == 3
    # The other side of this battle and a different battle each used exactly this text.
    assert {citation(link.reader) for link in references(library, key)} == {enemy, new_key}
    parallel, = references(library, enemy)
    assert citation(parallel.source) == key and parallel.source.record_id == published.record_id
    inherited_link, = references(library, new_key)
    assert inherited_link.source.record_id == first.record_id


def test_researcher_infers_subject_and_destination_from_order_without_access_to_the_answer():
    sim, battle, actor, _ = _game(years=0)
    road = sim.world.record_event(WorldEventRecord(
        kind="route_blocked", year=sim.world.year, location_id=actor.location_id,
        render_params={"from_location_id": actor.location_id, "to_location_id": "loc_sunken_ruins"},
    ))
    sim.world.year += BURIAL_YEARS
    for event, role in ((battle, "first"), (road, "there")):
        plan = next(p for p in excavation_options(sim, actor.char_id) if p.key.source_id == event.record_id)
        key = citation(excavate(sim, plan))
        reading = preview(sim, key, actor.char_id)
        assert reading.infer_role() is None
        while reading.unknown:
            study(sim, key, actor.char_id)
            reading = preview(sim, key, actor.char_id)
        assert reading.choices and reading.asks_destination == (role == "there")
        expected = dict(event.tablets[0].names)[role]
        assert replace(reading, answer="unavailable").infer_role() == expected
        for order in ("SVO", "SOV", "VSO", "OSV", "OVS", "VOS"):
            inferred = replace(reading, order=order, choices=("A", "B"), answer="unavailable").infer_role()
            assert inferred == ("A" if (order in {"SVO", "SOV", "VSO"}) == (role == "first") else "B")


def test_passive_knowledge_discoveries_use_real_local_people_only_and_can_cross_generations():
    sim, event, a, b = _game()
    world = sim.world

    def discover(actor, site):
        return world.record_event(WorldEventRecord(
            kind="discovery", year=world.year, location_id=site, primary_actor_id=actor.char_id,
            summary_key="events.discovery.summary",
            render_params={"name": actor.name, "item": "Gold", "extra_key": "discovery_extra_knowledge"},
        ))

    assert not discover(b, a.location_id).render_params.get("chronicle")
    find = discover(a, a.location_id)
    assert "tablet" in render_event_record(find, world=world, locale="en", strict=True)
    key = citation(find)
    assert key.source_id == event.record_id and event.tablets[0].culture_key != a.culture_key
    b.culture_key = a.culture_key
    world.year += 30
    for _ in range(3):
        discover(b, b.location_id)
    archive = Archive.current(_reload(sim).world)
    assert archive.published[key].primary_actor_id == b.char_id != archive.finds[key].primary_actor_id
    assert archive.published[key].year - event.year == 330
    tablet, = archive.published[key].tablets
    assert tablet.frame_key == "annals_reading" and tablet.culture_key == b.culture_key
    assert b.name in tablet.surface


def test_missing_sources_false_progress_and_forged_reader_claims_are_rejected():
    sim, _, a, _ = _game()
    key = citation(excavate(sim, excavation_options(sim, a.char_id)[0]))
    study(sim, key, a.char_id)
    state = sim.to_dict()
    for field, value in (("source_id", "bogus"), ("site_id", "loc_stormwatch_keep"), ("words", {}),
                         ("seal", "other"), ("published", True), ("cursor", -1), ("skills", {"khazic": True}),
                         ("culture", "aethic_heartlanders"), ("citations", ["later"])):
        corrupt = deepcopy(state)
        corrupt["world"]["event_records"][-1]["render_params"]["chronicle"][field] = value
        with pytest.raises(ValueError):
            Simulator.from_dict(corrupt)
    record = sim.world.event_records[-1]
    record.cause_event_ids.clear()
    with pytest.raises(ValueError, match="citation"):
        sim.to_dict()


@pytest.mark.parametrize("choice", ["retreat", "proceed_cautiously"])
def test_distant_dig_waits_for_actual_arrival_and_survives_a_save_at_the_decision(tmp_path, choice):
    sim, event, a, b = _game(local=False)
    plan = excavation_options(sim, a.char_id)[0]
    assert plan.travel and plan.key.source_id == event.record_id
    run = excavate(sim, plan)
    assert run.itinerary.active_leg.origin == plan.origin
    assert sim.world.character_presence_location_id(a) is None
    assert plan.key not in {p.key for p in excavation_options(sim, b.char_id)}
    assert sim.advance_until_decision(100) == plan.travel.outbound + 1
    assert sim.world.character_presence_location_id(a) == plan.key.site_id
    assert not Archive.current(sim.world).finds
    with pytest.raises(ValueError):
        excavation_options(sim, b.char_id)
    path = str(tmp_path / "dig.json")
    assert save_simulation(sim, path)
    other = load_simulation(path)
    assert other and other.to_dict() == sim.to_dict()
    for game in (sim, other):
        assert game.resolve_adventure_choice(run.adventure_id, choice)
        game.advance_until_decision(130)
    assert sim.to_dict() == other.to_dict()
    archive = Archive.current(_reload(other).world)
    if choice == "retreat":
        assert not archive.finds and plan.key in {p.key for p in excavation_options(sim, b.char_id)}
    else:
        assert run.objective.status == "completed" and run.outcome == "safe_return"
        assert archive.finds[plan.key].location_id == run.destination
        assert archive.finds[plan.key].primary_actor_id == a.char_id
        assert run.origin == sim.world.character_presence_location_id(a)
        assert not run.loot_summary


def test_history_pressure_during_a_dig_preserves_the_reservation_choice_and_result():
    sim, _, actor, _ = _game(local=False)
    plan = excavation_options(sim, actor.char_id)[0]
    run = excavate(sim, plan)
    sim.advance_until_decision(100)
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    other = _reload(sim)
    archive = Archive.current(other.world)
    assert plan.key in archive.reserved and plan.key not in archive.finds
    assert other.resolve_adventure_choice(run.adventure_id, "proceed_cautiously")
    other.advance_until_decision(130)
    other.world.year += 300
    compact_world_history(other.world, max_event_records=1, recent_years=0, max_completed_adventures=1)
    recovered = Archive.current(_reload(other).world)
    assert plan.key not in recovered.reserved and recovered.finds[plan.key].primary_actor_id == actor.char_id


def test_dig_cannot_be_redirected_or_combined_with_an_unrelated_request():
    sim, event, a, _ = _game(local=False)
    with pytest.raises(ValueError):
        AdventureObjective(excavation_id=event.record_id, sought_asset="moon_silver").validate()
    run = excavate(sim, excavation_options(sim, a.char_id)[0])
    run.objective.excavation_id = "unknown"
    with pytest.raises(ValueError, match="Excavation"):
        sim.to_dict()
