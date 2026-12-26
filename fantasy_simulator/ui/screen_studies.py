"""Browse dated readings, then optionally spend one day on a new observation."""

from __future__ import annotations

from ..i18n import get_locale, tr
from .screen_simulation import Simulator
from ..app.archive_visits import ArchiveVisit, archive_visits, consult_copy
from ..app.inscription_studies import StudyOption, study_inscription, study_options
from ..world import World
from ..world_event.models import WorldEventRecord
from ..world_event.rendering import render_event_record
from ..world_language.inscriptions import InscriptionReading, modern_surface, reading_for
from ..world_language.studies import saved_reading
from .inscription_presenter import lesson_word
from .screen_input import _get_numeric_choice
from .ui_context import UIContext


def _gloss(reading: InscriptionReading) -> str:
    if reading.proficiency >= 75:
        return tr("assets.inscription_gloss", text=reading.text.translation(get_locale()))
    if reading.words:
        return tr("assets.inscription_partial", text=reading.partial_gloss(get_locale()))
    return tr("assets.inscription_unread")


def _print_note(world: World, ctx: UIContext, note: WorldEventRecord) -> None:
    reading = saved_reading(note)
    current = world.location_name(note.location_id or "")
    site = note.render_params.get("site_name_at_study")
    if site is None:
        site = tr("study.site_today", current=current)
    elif current != site:
        site = tr("study.renamed", original=site, current=current)
    ctx.out.print_line(tr("study.entry", year=note.year, month=note.month, day=note.day, site=site,
                          report=render_event_record(note, world=world)))
    ctx.out.print_dim(f"  {_gloss(reading)}")
    if note.secondary_actor_ids:
        meaning = lesson_word(reading, note.render_params["taught_root"])
        ctx.out.print_line(tr("study.memory", word=meaning, name=note.render_params["pupil"]))


def _show_history(world: World, ctx: UIContext) -> None:
    groups: dict[str, list[WorldEventRecord]] = {}
    for note in world.get_events_by_kind("inscription_studied"):
        groups.setdefault(note.render_params["artifact_id"], []).append(note)
    lessons: dict[str, list[WorldEventRecord]] = {}
    for lesson in world.get_events_by_kind("archive_consulted"):
        lessons.setdefault(lesson.render_params["note_id"], []).append(lesson)
    for key, records in groups.items():
        item = world.assets.artifacts[key]
        ctx.out.print_heading(tr("study.source", site=world.location_name(item.origin_site_id),
                                 year=item.creation_year, text=item.inscription))
        modern = modern_surface(world, item)
        if modern and modern != item.inscription:
            ctx.out.print_dim(tr("study.modern", year=world.year, text=modern))
        for record in records:
            _print_note(world, ctx, record)
            for lesson in lessons.get(record.record_id, []):
                _print_lesson(world, ctx, record, lesson)


def _print_lesson(world: World, ctx: UIContext, note: WorldEventRecord, lesson: WorldEventRecord) -> None:
    student = world.get_character_by_id(lesson.primary_actor_id or "")
    if student is None:
        raise ValueError("Missing student")
    root = lesson.render_params["taught_root"]
    key = "study.learned" if root else "study.revisited"
    meaning = lesson_word(saved_reading(note), root) if root else ""
    ctx.out.print_line(tr(key, year=lesson.year, month=lesson.month, day=lesson.day, name=student.name, word=meaning))
    if "recovered_original" in lesson.render_params:
        key = "study.recovered" if lesson.render_params["recovered_original"] else "study.already_taken"
        ctx.out.print_dim(tr(key))
    if student.alive:
        item = world.assets.artifacts[note.render_params["artifact_id"]]
        reading = reading_for(world, item, student)
        if reading:
            ctx.out.print_dim(tr("study.after", name=student.name, reading=_gloss(reading)))


def _describe_option(world: World, option: StudyOption) -> str:
    reader = world.get_character_by_id(option.reader_id)
    if reader is None:
        raise ValueError("Missing inscription reader")
    site = world.location_name(option.site_id)
    if option.survey:
        return tr("study.survey", name=reader.name, site=site,
                  destination=world.location_name(option.survey.destination))
    if option.pupil_id and option.taught_root:
        pupil = world.get_character_by_id(option.pupil_id)
        if pupil:
            return tr("study.teach", name=reader.name, pupil=pupil.name, site=site,
                      word=lesson_word(option.reading, option.taught_root))
    return tr("study.record", name=reader.name, site=site)


def _visit_summary(world: World, visit: ArchiveVisit, ctx: UIContext, index: int) -> None:
    student = world.get_character_by_id(visit.student_id)
    note = world.get_event_by_id(visit.note_id)
    if not student or not note:
        raise ValueError("Missing student or note")
    title = tr("study.visitor", name=student.name, site=world.location_name(visit.destination),
               year=note.year, reader=note.render_params["reader"])
    ctx.out.print_line(f"{index}. {title}")
    if visit.recovery_operation:
        ctx.out.print_line("   " + tr("study.seek_original"))
    reading = saved_reading(note)
    meanings = " / ".join(lesson_word(reading, word) for word in visit.words)
    ctx.out.print_dim(f"   {reading.text.surface}   {meanings or tr('study.no_lesson')}")
    travel = visit.travel
    cost = tr("study.local")
    if travel:
        route = " → ".join(world.location_name(site) for site in travel.route)
        cost = tr("study.route", route=route, outbound=travel.outbound, handling=travel.handling,
                  returning=travel.returning, budget=travel.budget)
    ctx.out.print_dim(f"   {cost}")


def _choose_visit(sim: Simulator, ctx: UIContext, visits: list[ArchiveVisit]) -> bool:
    for index, visit in enumerate(visits, 1):
        _visit_summary(sim.world, visit, ctx, index)
    selected = _get_numeric_choice(tr("study.visit_prompt"), len(visits), ctx=ctx, retry=True)
    if selected is None:
        return False
    visit = visits[selected]
    note = sim.world.get_event_by_id(visit.note_id)
    if not note:
        raise ValueError("Missing archive note")
    reading = saved_reading(note)
    if visit.travel:
        ctx.out.print_warning(tr("study.risk" if visit.words else "study.pickup_risk"))
    if visit.words:
        for index, word in enumerate(visit.words, 1):
            ctx.out.print_line(f"{index}. {lesson_word(reading, word)}")
        prompt = tr("study.travel_prompt" if visit.travel else "study.learn_prompt")
    else:
        prompt = tr("study.pickup_confirm")
    chosen = _get_numeric_choice(prompt, len(visit.words) or 1, ctx=ctx, retry=True)
    if chosen is None:
        return False
    result = consult_copy(sim, visit, visit.words[chosen] if visit.words else None)
    if isinstance(result, WorldEventRecord):
        _print_lesson(sim.world, ctx, note, result)
    else:
        ctx.out.print_line(result.summary_log[0])
        if visit.travel:
            ctx.out.print_dim(tr("watch.window", day=visit.travel.objective_day))
    return True


def show_studies(sim: Simulator, ctx: UIContext) -> bool:
    out = ctx.out
    out.print_heading(tr("study.menu"))
    _show_history(sim.world, ctx)
    if sim.get_pending_adventure_choices():
        out.print_warning(tr("auto_pause_pending_decision"))
        return False
    options = study_options(sim)
    visits = archive_visits(sim)
    if not options and not visits:
        out.print_dim(tr("study.none"))
        return False
    if options:
        out.print_line(tr("study.cost"))
    for index, option in enumerate(options, 1):
        out.print_line(f"{index}. {_describe_option(sim.world, option)}")
        out.print_dim(f"   {option.reading.text.surface}   {_gloss(option.reading)}")
    if visits:
        out.print_line(f"{len(options) + 1}. " + tr("study.browse"))
    selected = _get_numeric_choice(tr("study.prompt"), len(options) + bool(visits), ctx=ctx, retry=True)
    if selected is None:
        return False
    if selected == len(options):
        return _choose_visit(sim, ctx, visits)
    note = study_inscription(sim, options[selected])
    _print_note(sim.world, ctx, note)
    return True
