"""Some of the people named on the oldest tablets are still alive."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.fieldwork import prepare
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_actions import read_rubbing
from fantasy_simulator.ui.chronicle_presenter import show_original
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx


def episode(kind="marriage", other="Zugara"):
    world = campaign_world(3, 1)
    sim = Simulator(world, seed=1, events_per_year=0, adventure_steps_per_year=0, world_changes_per_year=0)
    a, b, c = world.characters
    site = "loc_silverbrook"
    for person, name in zip(world.characters, ["アリス", other, other]):
        person.name = name
        person.location_id = site
        person.known_languages = {"orcish_steppe": 5}
    world.mark_location_visited(site)
    event = world.record_event(WorldEventRecord(
        kind=kind, year=world.year, location_id=site, primary_actor_id=a.char_id, secondary_actor_ids=[b.char_id],
        render_params={"name1": a.name, "name2": b.name, "name": a.name, "target": b.name, "target_id": b.char_id,
                       "rescuer": b.name},
    ))
    world.year += 300
    key = Key(event.record_id, site)
    excavate(sim, next(p for p in excavation_options(sim, c.char_id) if p.key == key))
    return sim, key


def death(world, person):
    person.alive = False
    return world.record_event(WorldEventRecord(
        kind="death", year=world.year, day=10, location_id=person.location_id, primary_actor_id=person.char_id,
        render_params={"name": person.name},
    ))


@pytest.mark.parametrize("kind,verb", [
    ("marriage", "wed"), ("dying_rescued", "save"), ("adventure_rescued", "save"),
])
def test_only_the_people_in_the_original_episode_recognize_its_action(kind, verb):
    sim, key = episode(kind)
    world = sim.world
    a, b, c = world.characters
    before = deepcopy(sim.to_dict())
    for person in (a, b):
        reading = preview(sim, key, person.char_id)
        assert reading.known == (verb,) and reading.unknown == ("at",)
        assert reading.testimony == {"person": person.char_id, "verb": verb}
        assert "アリス" not in reading.text.surface
        passive, _, _ = prepare(world, Archive.current(world), key, person, commissioned=False)
        assert not passive.known and not passive.testimony
    assert b.name == c.name and not preview(sim, key, c.char_id).known
    assert before == sim.to_dict()


def test_making_the_same_marks_for_both_people_is_too_ambiguous_for_an_interview():
    sim, key = episode(other="Arisu")
    reading = preview(sim, key, sim.world.characters[0].char_id)
    assert reading.text.surface.count("Arisu") == 2
    assert not reading.testimony and not reading.known


def test_the_witness_can_die_between_identifying_the_action_and_someone_elses_publication():
    sim, key = episode()
    a, witness, other = sim.world.characters
    first = study(sim, key, witness.char_id)
    note = first.render_params["chronicle"]
    assert not note["published"] and set(note["words"]) == {"at", "wed"}
    assert key.source_id not in first.cause_event_ids
    death(sim.world, witness)
    with pytest.raises(ValueError):
        preview(sim, key, witness.char_id)
    reading = preview(sim, key, other.char_id)
    assert not reading.testimony and reading.method == "roles"
    assert reading.citations == (first.record_id,)
    assert reading.infer_role() == a.name
    final = study(sim, key, other.char_id, a.name)
    assert final.render_params["chronicle"]["published"] and first.record_id in final.cause_event_ids
    assert key.source_id in final.cause_event_ids
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    saved = sim.to_dict()
    assert Simulator.from_dict(deepcopy(saved)).to_dict() == saved


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_firsthand_gloss_is_visible_before_spending_a_day_and_in_the_history(locale):
    sim, key = episode()
    actor = sim.world.characters[1]
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        ctx = _ctx("2", "")
        assert not read_rubbing(sim, ctx, key)
        assert tr("chronicle.witness", reader="") in ctx.out.text
        gloss = tr("chronicle.testimony", name=actor.name, age=300, word="casno", meaning=tr("chronicle.verb.wed"))
        assert gloss in ctx.out.text and sim.to_dict() == before
        study(sim, key, actor.char_id)
        sim.world.year += 10
        ctx = _ctx()
        show_original(sim.world, Archive.current(sim.world), key, ctx)
        assert gloss in ctx.out.text


@pytest.mark.parametrize("change", ["actor", "person", "verb", "missing", "earlier", "same_day"])
def test_another_reader_and_a_posthumous_witness_cannot_claim_the_memory(change):
    sim, key = episode()
    _, actor, other = sim.world.characters
    note = study(sim, key, actor.char_id)
    died = death(sim.world, actor)
    saved = sim.to_dict()
    events = saved["world"]["event_records"]
    record = next(e for e in events if e["record_id"] == note.record_id)
    receipt = record["render_params"]["chronicle"]
    if change == "actor":
        record["primary_actor_id"] = other.char_id
        receipt["culture"] = other.culture_key
    elif change == "missing":
        del receipt["testimony"]
    elif change in ("earlier", "same_day"):
        end = next(e for e in events if e["record_id"] == died.record_id)
        end["day"] = record["day"] - int(change == "earlier")
        if change == "same_day":
            events.remove(end)
            events.insert(events.index(record), end)
    else:
        receipt["testimony"][change] = other.char_id if change == "person" else "save"
    with pytest.raises(ValueError):
        Simulator.from_dict(saved)
