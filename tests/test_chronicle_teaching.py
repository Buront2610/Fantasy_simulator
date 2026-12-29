"""A scholar can bring back the precise word buried with an old tablet."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.app.medicine_opening import TOWN
from fantasy_simulator.app.teaching import teach, teaching_options
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.chronicles.threads import follow
from fantasy_simulator.i18n import use_locale
from fantasy_simulator.language.loan_history import loan_at, transmission
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_teaching import choose_lesson
from fantasy_simulator.ui.chronicle_words import loan_route
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx
from tests.test_language_bedside import _deliver


def _open():
    sim = _deliver()
    world = sim.world
    world.year = 1300
    treatment, = world.get_events_by_kind("adventure_medicine_given")
    key = Key(treatment.record_id, TOWN)
    excavate(sim, next(option for option in excavation_options(sim, "rowan") if option.key == key))
    assert not teaching_options(sim)
    first = study(sim, key, "rowan")
    assert "remedy" in first.render_params["chronicle"]["words"]
    assert not first.render_params["chronicle"]["published"] and not teaching_options(sim)
    publication = study(sim, key, "rowan")
    return sim, key, publication


def _plan(sim, teacher="rowan"):
    return next(plan for plan in teaching_options(sim) if plan.teacher_id == teacher and plan.lesson.root == "remedy")


def test_teaching_an_ancient_remedy_does_not_delay_road_contact_for_salt():
    sim, _, _ = _open()
    teach(sim, _plan(sim))
    world = Simulator.from_dict(sim.to_dict()).world
    assert world.apply_route_blocked_change("route_014", True)
    reopening = world.apply_route_blocked_change("route_014", False)
    transfers = [entry.payload["root_key"] for entry in world.language_evolution_history
                 if entry.kind == "borrowing" and entry.cause_event_id == reopening.record_id]
    assert transfers == ["salt"]


def test_the_community_can_readopt_its_pre_contact_form_and_excavate_the_lesson_another_300_years_later():
    sim, key, publication = _open()
    world = sim.world
    original = Archive.current(world).originals[key].tablet
    before, day = original.surface, sim.elapsed_days
    plan = _plan(sim)
    assert plan.lesson.original == plan.lesson.form != plan.lesson.previous
    assert plan.lesson.original in before
    taught = teach(sim, plan)
    assert sim.elapsed_days == day + 1
    assert taught.cause_event_ids == [publication.record_id]
    assert taught.tablets[0].surface.split().count(plan.lesson.form) == 1
    assert taught.tablets[0].frame_key == "annals_revive"
    assert not any(p.teacher_id == "rowan" for p in teaching_options(sim))
    grammar = scribal_grammar(world)
    cursor = len(world.language_evolution_history)
    loan = loan_at(grammar, cursor)
    assert loan.change.payload["source_cursor"] == str(original.cursor)
    assert loan.previous.surface == plan.lesson.previous
    route = loan_route(world, [cursor])
    assert route.count(plan.lesson.original) == 1
    assert all(piece in route for piece in ("1000", "1300", "Rowan", "Aethic Common"))
    # The first change and the original are from the same year. The paper trail distinguishes them.
    old = grammar.lexeme("aethic_common", "remedy", cursor=original.cursor)
    revived = grammar.lexeme("aethic_common", "remedy")
    assert transmission(grammar, old, revived, cursor) == (loan,)
    assert read_text(grammar, original, 1000).surface == before
    lesson = Key(taught.record_id, TOWN)
    archive = Archive.current(world)
    assert any(t.reason == "lesson" and t.copies == (lesson,) for t in follow(archive, key))
    assert lesson not in archive.finds
    world.year = 1600
    excavate(sim, next(p for p in excavation_options(sim, "rowan") if p.key == lesson))
    for _ in range(5):
        reading = preview(sim, lesson, "rowan")
        event = study(sim, lesson, "rowan", reading.infer_role())
        if event.render_params["chronicle"]["published"]:
            break
    compact_world_history(world, max_event_records=1, recent_years=0)
    state = sim.to_dict()
    restored = Simulator.from_dict(deepcopy(state))
    assert restored.to_dict() == state
    links = follow(Archive.current(restored.world), lesson)
    assert [(t.reason, t.copies) for t in links if t.reason == "source"] == [("source", (key,))]


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_foreign_teacher_adapts_the_old_form_with_a_preview_and_no_cost_to_cancel(locale):
    sim, key, _ = _open()
    world = sim.world
    with use_locale(locale):
        archive = Archive.current(world)
        plan = _plan(sim, "selka")
        old, loan = plan.lesson.original, plan.lesson.form
        assert loan != old
        choice = str(teaching_options(sim).index(plan) + 1)
        before = deepcopy(sim.to_dict())
        ctx = _ctx(choice, "")
        assert not choose_lesson(sim, ctx, archive)
        assert sim.to_dict() == before
        assert all(t in ctx.out.text for t in (old, loan, "25", plan.lesson.previous))
        ctx = _ctx(choice, "1")
        assert choose_lesson(sim, ctx, archive)
        taught, = world.get_events_by_kind("word_taught")
        tablet, = taught.tablets
        assert tablet.frame_key == "annals_teach"
        assert old in tablet.surface and loan in tablet.surface and tablet.surface.isascii()
        assert tablet.surface in ctx.out.text
        route = loan_route(world, [len(world.language_evolution_history)])
        assert all(piece in route for piece in ("1000", "1300", old, loan, "Selka", "Quenic"))
        assert world.language_evolution_history[-1].payload["source_form"] == old
        assert scribal_grammar(world).lexeme("quenic", "remedy").surface == loan
        assert not any(p.lesson.recipient == "quenic" for p in teaching_options(sim))
        state = sim.to_dict()
        assert Simulator.from_dict(deepcopy(state)).to_dict() == state


def test_unavailable_speaker_changed_terms_and_a_failed_day_leave_no_partial_lesson(monkeypatch):
    sim, _, _ = _open()
    actor = sim.world.get_character_by_id("rowan")
    plan = _plan(sim)
    actor.known_languages["aethic_common"] = 34
    with pytest.raises(ValueError, match="stale"):
        teach(sim, plan)
    actor.known_languages["aethic_common"] = plan.lesson.fluency
    with pytest.raises(ValueError, match="stale"):
        teach(sim, replace(plan, lesson=replace(plan.lesson, form="invented")))
    state = deepcopy(sim.to_dict())
    with monkeypatch.context() as patch:
        patch.setattr(sim, "advance_until_decision", lambda days: 0)
        with pytest.raises(ValueError, match="exactly one day"):
            teach(sim, plan)
    assert sim.to_dict() == state
    assert _plan(sim) == plan


def test_forged_or_incomplete_loan_cannot_be_loaded():
    sim, key, _ = _open()
    event = teach(sim, _plan(sim))
    state = sim.to_dict()
    for field in ("cursor", "no_loan", "different_citation", "no_publication", "no_tablet", "form", "skill"):
        raw = deepcopy(state)
        records = raw["world"]["event_records"]
        saved = next(e for e in records if e["record_id"] == event.record_id)
        history = raw["world"]["language_evolution_history"]
        if field == "cursor":
            history[-1]["payload"]["source_cursor"] = str(len(history))
        elif field == "no_loan":
            history.pop()
        elif field == "different_citation":
            saved["cause_event_ids"] = [key.source_id]
        elif field == "no_publication":
            saved["render_params"]["lesson"]["publication"] = key.source_id
        elif field == "no_tablet":
            saved["tablets"] = []
        elif field == "form":
            history[-1]["payload"]["form"] += "x"
        else:
            saved["render_params"]["lesson"]["fluency"] = True
        with pytest.raises(ValueError):
            Simulator.from_dict(raw)


def test_a_loan_can_be_taught_from_an_older_loan_after_the_previous_donor_changed():
    sim, key, _ = _open()
    first = teach(sim, _plan(sim))
    world = sim.world
    source = Archive.current(world).originals[key].tablet
    changes = world.language_evolution_history
    then = len(changes)
    year = world.year + 1
    changes.append(Change(year, "aethic_common", kind="lexical", payload={"root_key": "remedy", "form": "aze"}))
    grammar = scribal_grammar(world)
    old = grammar.lexeme("aethic_common", "remedy", cursor=source.cursor)
    copied = grammar.borrowing("sindral", "remedy", year=year, source_language="aethic_common", source_root="remedy",
                               source_cursor=then, cause_key="word_taught", cause_event_id=first.record_id)
    grammar = world.language_engine.grammar_at([*changes, copied])
    path = transmission(grammar, old, grammar.lexeme("sindral", "remedy"), len(changes) + 1)
    assert [hop.cursor for hop in path] == [then, len(changes) + 1]
    with pytest.raises(ValueError):
        grammar.borrowing("sindral", "remedy", year=year, source_language="aethic_common", source_root="remedy",
                          source_cursor=then)
    for cursor in (False, -1, then + 1, "0"):
        with pytest.raises(ValueError):
            grammar.borrowing("sindral", "remedy", year=year - 1, source_language="aethic_common",
                              source_root="remedy", source_cursor=cursor, cause_key="word_taught")
