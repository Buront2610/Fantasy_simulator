"""The clay does not teleport. Evidence arrives with a named traveller or the reader's own work."""

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.app.teaching import teach, teaching_options
from fantasy_simulator.chronicles.archive import Archive, Key, citation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.ui.chronicle_presenter import show_citations, show_page
from tests.test_adventure_decisions import _ctx
from tests.test_market_annals import delivery, journey


def discover(world, actor):
    return world.record_event(WorldEventRecord(
        kind="discovery", year=world.year, location_id=actor.location_id, primary_actor_id=actor.char_id,
        summary_key="events.discovery.summary",
        render_params={"name": actor.name, "item": "Gold", "extra_key": "discovery_extra_knowledge"},
    ))


def two_desks():
    sim, shipment = delivery()
    world = sim.world
    world.year += 300
    author, reader = world.characters
    author.known_languages = {"quenic": 90}
    reader.known_languages = {"orcish_steppe": 90}
    reader.location_id = shipment.tablets[0].site_id
    world.mark_location_visited(reader.location_id)
    discovery = discover(world, author)
    publication = discover(world, author)
    assert citation(discovery) == Key(shipment.record_id, shipment.tablets[1].site_id)
    assert publication.render_params["chronicle"]["published"]
    plan, = excavation_options(sim, reader.char_id)
    excavate(sim, plan)
    return sim, publication, plan.key, author, reader


def test_a_teacher_needs_the_same_local_copy_as_a_reader_and_must_cite_its_delivery():
    sim, publication, key, author, teacher = two_desks()
    teacher.known_languages["aethic_common"] = 90
    assert not any(plan.teacher_id == teacher.char_id for plan in teaching_options(sim))
    copy = journey(sim, author, teacher.location_id)
    plan = next(p for p in teaching_options(sim) if p.teacher_id == teacher.char_id and p.lesson.root == "salt")
    assert plan.delivery == copy.record_id and plan.lesson.original == "liala"
    lesson = teach(sim, plan)
    assert lesson.cause_event_ids == [publication.record_id, copy.record_id]
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()
    state = sim.to_dict()
    row = next(e for e in state["world"]["event_records"] if e["record_id"] == lesson.record_id)
    row["cause_event_ids"] = [publication.record_id]
    with pytest.raises(ValueError, match="available to this teacher"):
        Simulator.from_dict(state)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_a_translation_only_becomes_a_parallel_text_after_the_journey(locale):
    sim, publication, key, author, reader = two_desks()
    volume = publication.record_id
    world = sim.world
    origin = author.location_id
    before = preview(sim, key, reader.char_id)
    assert before.method == "trace" and not before.citations
    assert volume in preview(sim, key, author.char_id).citations
    event = journey(sim, author, reader.location_id)
    assert "consignment" in event.render_params and volume in event.cause_event_ids
    arrival = event.record_id
    after = preview(sim, key, reader.char_id)
    assert after.method == "parallel" and after.citations == (volume,)
    assert after.deliveries == {volume: arrival}
    with use_locale(locale):
        route = tr("chronicle.copy_leg", year=world.year, name=author.name, origin=world.location_name(origin),
                   target=world.location_name(reader.location_id))
        assert tr("chronicle.copy_delivered") in render_event_record(event, world=world, strict=True)
        ctx = _ctx()
        show_citations(world, Archive.current(world), after, ctx)
        assert route in ctx.out.text
        result = study(sim, key, reader.char_id)
        assert {arrival, volume} <= set(result.cause_event_ids)
        compact_world_history(world, max_event_records=1, recent_years=0)
        saved = sim.to_dict()
        loaded = Simulator.from_dict(saved)
        assert loaded.to_dict() == saved
        ctx = _ctx()
        show_page(loaded.world, Archive.current(loaded.world), key, ctx)
        assert route in ctx.out.text


def test_a_second_carrier_can_relay_the_same_volume_but_not_return_it_to_its_source():
    sim, publication, key, author, reader = two_desks()
    author.job = "Warrior"
    first = journey(sim, author, reader.location_id)
    reader.job = "Warrior"
    second = journey(sim, reader, "loc_ashenvale")
    assert not first.tablets and not second.tablets
    assert second.render_params["manuscript"]["source"] == first.record_id
    assert second.render_params["manuscript"]["publication"] == publication.record_id
    assert preview(sim, key, reader.char_id).deliveries == {publication.record_id: second.record_id}
    assert "manuscript" not in journey(sim, reader, author.location_id).render_params
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    archive = Archive.current(Simulator.from_dict(sim.to_dict()).world)
    assert [e.primary_actor_id for e in archive.itinerary(second.record_id)] == [author.char_id, reader.char_id]
    assert len(archive.copies) == 2


def test_a_partial_note_does_not_travel_or_help_a_different_team():
    sim, shipment = delivery()
    world = sim.world
    world.year += 300
    author, reader = world.characters
    author.known_languages = reader.known_languages = {"orcish_steppe": 90}
    dig = discover(world, author)
    step = discover(world, author)
    assert not step.render_params["chronicle"]["published"]
    scholar = Archive.current(world)
    project = citation(dig)
    other = Key(shipment.record_id, shipment.tablets[0].site_id)
    assert scholar.at_desk(project, reader.location_id, reader.char_id, commissioned=False).words
    assert scholar.at_desk(other, reader.location_id, author.char_id, commissioned=False).words
    assert not scholar.at_desk(other, author.location_id, reader.char_id, commissioned=False).words
    assert "manuscript" not in journey(sim, author, other.site_id).render_params


@pytest.mark.parametrize("forged", ["source", "publication", "route", "cause", "citation", "date", "carrier"])
def test_missing_or_forged_links_in_a_chain_are_rejected(forged):
    sim, publication, key, author, reader = two_desks()
    author.job = "Warrior"
    delivery_event = journey(sim, author, reader.location_id)
    reading = study(sim, key, reader.char_id)
    saved = sim.to_dict()
    records = {record["record_id"]: record for record in saved["world"]["event_records"]}
    trip = records[delivery_event.record_id]
    if forged == "cause":
        trip["cause_event_ids"].remove(publication.record_id)
    elif forged == "citation":
        records[reading.record_id]["render_params"]["chronicle"]["deliveries"].clear()
    elif forged == "date":
        trip["year"] -= 1
    elif forged == "carrier":
        trip["primary_actor_id"] = None
    else:
        trip["render_params"]["manuscript"][forged] = delivery_event.record_id
    with pytest.raises(ValueError):
        Simulator.from_dict(saved)
