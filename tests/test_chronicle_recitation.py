"""A recovered word can reconnect living learners, but an edition alone cannot teach a language."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, study
from fantasy_simulator.app.recitation import recitations, recite
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.recital import voices
from fantasy_simulator.chronicles.threads import follow
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_dialects import show_dialect
from fantasy_simulator.ui.screen_chronicles import _follow
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_practice import years
from tests.test_language_arrivals import _arrive
from tests.test_regional_dialects import ABBEY, COAST, found


def publish(sim, source, reader):
    plan = next(p for p in excavation_options(sim, reader.char_id) if p.key.source_id == source.record_id)
    excavate(sim, plan)
    publication = study(sim, plan.key, reader.char_id)
    assert publication.render_params["chronicle"]["published"]
    return plan.key


def school():
    sim, _, _, language = found()
    first, scholar, second = sim.world.characters
    text = _arrive(sim, 2, 1051, ABBEY, language="khazic")
    scholar.known_languages[language] = 80
    sim.world.year += 200
    key = publish(sim, text, scholar)
    first.known_languages[language] = 30
    second.known_languages[language] = 25
    scholar.location_id = COAST
    return sim, key, language


def test_one_days_reading_starts_conversations_and_becomes_an_excavatable_account():
    sim, key, language = school()
    world = sim.world
    first, scholar, second = world.characters
    archive = Archive.current(world)
    before = deepcopy(sim.to_dict())
    best, other = recitations(sim, archive, key)
    assert (best.name, other.name) == (first.name, second.name)
    assert before == sim.to_dict()
    passive = Simulator.from_dict(before)
    day = sim.elapsed_days
    record = recite(sim, best)
    assert sim.elapsed_days == day + 1 and first.known_languages[language] == 35
    assert record.cause_event_ids == [archive.published[key].record_id]
    tablet, = record.tablets
    assert "‹dirre›" in tablet.surface and first.name in tablet.surface
    assert tablet.language_key == language
    opened = Archive.current(world)
    link, = [t for t in follow(opened, key) if t.reason == "recital"]
    assert link.copies == (Key(record.record_id, ABBEY),)
    years(passive, 2)
    assert passive.world.characters[2].known_languages[language] == 25
    years(sim, 2)
    assert second.known_languages[language] == 35
    volume = archive.published[key].record_id
    recital, gained = voices(world, volume, language)
    assert recital == record and gained.primary_actor_id == second.char_id
    assert gained.render_params["practice"]["partner_id"] == first.char_id
    assert not voices(world, "another publication", language)
    compact_world_history(world, max_event_records=1, recent_years=0)
    sim = Simulator.from_dict(sim.to_dict())
    assert sim.world.get_event_by_id(record.record_id).tablets == (tablet,)
    ctx = _ctx("")
    show_dialect(sim.world, language, ctx, publication=volume)
    assert tr("chronicle.dialect_chain", count=2) in ctx.out.text
    assert first.name in ctx.out.text and second.name in ctx.out.text
    sim.world.year += 200
    reader = sim.world.characters[1]
    reader.location_id = ABBEY
    page = publish(sim, record, reader)
    link, = [t for t in follow(Archive.current(sim.world), page) if t.reason == "source"]
    assert link.copies == (key,)


def test_one_verb_once_per_learner_even_with_several_plates_and_after_reloading():
    sim, key, language = school()
    first, _, second = sim.world.characters
    first.known_languages[language] = 34
    first_choice, choice = recitations(sim, Archive.current(sim.world), key)
    assert first_choice.recital.after == 35
    recite(sim, choice)
    assert second.known_languages[language] == 30
    restored = Simulator.from_dict(sim.to_dict())
    archive = Archive.current(restored.world)
    remaining, = recitations(restored, archive, key)
    assert remaining.name == first.name
    # The same verb on another text may not be rehearsed with a second title.
    later = _arrive(restored, 0, restored.world.year, ABBEY, language="khazic")
    scholar = restored.world.characters[1]
    scholar.location_id = ABBEY
    restored.world.year += 200
    new = publish(restored, later, scholar)
    assert new != key
    assert not recitations(restored, Archive.current(restored.world), new)


@pytest.mark.parametrize("level", [0, 35, 75])
def test_works_only_for_a_half_remembered_dialect_and_a_published_verb(level):
    sim, key, language = school()
    world = sim.world
    for actor in world.characters:
        actor.known_languages[language] = level
    assert not recitations(sim, Archive.current(world), key)
    world.characters[0].known_languages[language] = 21
    archive = Archive.current(world)
    archive.published.clear()
    assert not recitations(sim, archive, key)


def test_cancel_stale_edition_or_failed_day_never_commits_partial_learning(monkeypatch):
    sim, key, _ = school()
    archive = Archive.current(sim.world)
    best = recitations(sim, archive, key)[0]
    before = deepcopy(sim.to_dict())
    assert not _follow(sim, _ctx("1", "1", ""), archive, key)[0]
    for changed in (replace(best, day=best.day + 1),
                    replace(best, recital=replace(best.recital, form="invented"))):
        with pytest.raises(ValueError, match="stale"):
            recite(sim, changed)
    with monkeypatch.context() as patch:
        patch.setattr(sim, "advance_until_decision", lambda days: 0)
        with pytest.raises(ValueError, match="exactly one day"):
            recite(sim, best)
    assert sim.to_dict() == before


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_reader_can_preview_the_word_and_find_the_new_speaker_in_the_dialect_history(locale):
    sim, key, language = school()
    with use_locale(locale):
        world = sim.world
        ctx = _ctx("1", "1", "1")
        assert _follow(sim, ctx, Archive.current(world), key) == (True, key)
        record, = world.get_events_by_kind("tablet_recited")
        assert record.tablets[0].surface in ctx.out.text
        assert tr("chronicle.recital_speaker", name=world.characters[0].name,
                  dialect=record.render_params["dialect"]) in ctx.out.text
        lore = _ctx("")
        show_dialect(world, language, lore)
        assert render_event_record(record, world=world, strict=True) in lore.out.text


@pytest.mark.parametrize("change", ["source", "speaker", "receipt", "no_tablet", "progress", "duplicate"])
def test_cannot_restore_unearned_progress_or_a_dangling_recital(change):
    sim, key, language = school()
    choice = recitations(sim, Archive.current(sim.world), key)[1]
    event = recite(sim, choice)
    saved = sim.to_dict()
    records = saved["world"]["event_records"]
    row = next(e for e in records if e["record_id"] == event.record_id)
    if change == "source":
        row["cause_event_ids"] = [key.source_id]
    elif change == "speaker":
        row["primary_actor_id"] = sim.world.characters[0].char_id
    elif change == "receipt":
        row["render_params"]["recital"]["after"] = True
    elif change == "no_tablet":
        del row["tablets"]
    elif change == "progress":
        sim.world.characters[2].known_languages[language] = 25
        with pytest.raises(ValueError, match="lost recital progress"):
            sim.to_dict()
        saved["characters"][2]["known_languages"][language] = 25
    else:
        duplicate = deepcopy(row)
        duplicate["record_id"] = "duplicate"
        records.append(duplicate)
    with pytest.raises(ValueError):
        Simulator.from_dict(saved)
