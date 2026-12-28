"""Browse dated readings, then optionally spend one day on a new observation."""

from __future__ import annotations

from ..i18n import get_locale, tr
from .screen_simulation import Simulator
from ..app.archive_visits import ArchiveVisit, archive_visits, consult_copy
from ..app.estate_visits import EstateVisit, copy_estate, estate_visits
from ..app.inscription_studies import StudyOption, study_inscription, study_options
from ..app.transport_plans import surveyed_repairs
from ..assets.roadwork import ROAD_SILVER
from ..app.writers import MAX_FOLLOW_YEARS, WriterHistory, follow_writer, writer_history, writers
from ..world import World
from ..world_event.models import WorldEventRecord
from ..world_event.rendering import render_event_record
from ..world_language.inscriptions import (
    FULL_TEXT_SCORE, InscriptionChange, InscriptionReading, compare_inscription, reading_for,
)
from ..world_language.studies import saved_reading
from ..world_history.repairs import repair_history
from .inscription_presenter import lesson_word, repair_history_lines, survey_hint
from .rescue_presenter import rescue_memories
from .screen_cargo import request_survey_repair
from .screen_chronicles import has_chronicles, show_chronicles
from .screen_input import _get_numeric_choice
from .ui_context import UIContext


def _gloss(reading: InscriptionReading) -> str:
    if reading.proficiency >= FULL_TEXT_SCORE:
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
    if "rescue_event_id" not in note.render_params:
        ctx.out.print_dim(f"  {_gloss(reading)}")
    if root := note.render_params.get("clue_root"):
        closure_id = note.render_params["survey"]["closure_event_id"]
        ctx.out.print_dim("  " + survey_hint(world, reading, root, note.render_params.get("arrival_id"), closure_id))
    if note.secondary_actor_ids:
        meaning = lesson_word(reading, note.render_params["taught_root"])
        ctx.out.print_line(tr("study.memory", word=meaning, name=note.render_params["pupil"]))


def _print_change(world: World, ctx: UIContext, change: InscriptionChange) -> None:
    kind = tr(f"study.change.{change.kind}")
    if change.before == change.after:
        ctx.out.print_dim(tr("study.reanalysis", year=change.year, kind=kind))
    else:
        ctx.out.print_dim(tr("study.change", year=change.year, kind=kind, before=change.before, after=change.after))
    if change.cause_event_id and (cause := world.get_event_by_id(change.cause_event_id)):
        ctx.out.print_dim("    " + render_event_record(cause, world=world))


def _show_history(world: World, ctx: UIContext) -> None:
    groups: dict[str, list[WorldEventRecord]] = {}
    for note in world.get_events_by_kind("inscription_studied"):
        groups.setdefault(note.render_params["artifact_id"], []).append(note)
    lessons: dict[str, list[WorldEventRecord]] = {}
    for lesson in world.get_events_by_kind("archive_consulted"):
        lessons.setdefault(lesson.render_params["note_id"], []).append(lesson)
    repairs = {row.survey.record_id: row for row in repair_history(world) if row.survey}
    for key, records in groups.items():
        item = world.assets.artifacts[key]
        ctx.out.print_heading(tr("study.source", site=world.location_name(item.origin_site_id),
                                 year=item.creation_year, text=item.inscription))
        modern, changes = compare_inscription(world, item)
        if len(changes) > 3:
            ctx.out.print_dim(tr("study.recent", count=len(changes)))
        for change in changes[-3:]:
            _print_change(world, ctx, change)
        if modern and modern != item.inscription:
            ctx.out.print_dim(tr("study.modern", year=world.year, text=modern))
        for record in records:
            _print_note(world, ctx, record)
            if repair := repairs.get(record.record_id):
                for line in repair_history_lines(world, repair, include_survey=False):
                    ctx.out.print_wrapped(line, indent=2)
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
    if option.survey and option.clue_root:
        plan = tr("study.survey", name=reader.name, site=site,
                  destination=world.location_name(option.survey.destination))
        if option.departure_id:
            plan += "  " + tr("study.delay")
        hint = survey_hint(world, option.reading, option.clue_root, option.arrival_id, option.survey.closure_event_id)
        return plan + "  " + hint + "  " + tr("study.careful_benefit")
    if option.pupil_id and option.taught_root:
        pupil = world.get_character_by_id(option.pupil_id)
        if pupil:
            word = lesson_word(option.reading, option.taught_root)
            if option.rescue_event_id and (rescue := world.get_event_by_id(option.rescue_event_id)):
                return tr("study.rescue_teach", name=reader.name, pupil=pupil.name, site=site, word=word,
                          year=rescue.year, month=rescue.month, day=rescue.day)
            return tr("study.teach", name=reader.name, pupil=pupil.name, site=site, word=word)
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
    _print_journey(world, visit, ctx)


def _print_journey(world: World, visit: ArchiveVisit | EstateVisit, ctx: UIContext) -> None:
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


def print_writer_history(
    sim: Simulator, ctx: UIContext, history: WriterHistory, *, since: int | None = None,
) -> None:
    out, world = ctx.out, sim.world
    out.print_heading(tr("writer.title", name=history.writer.name, year=world.year))
    memories = rescue_memories(world, history.events, history.writer.char_id)
    for event in history.events:
        if since is None or event.absolute_day > since:
            news = render_event_record(event, world=world)
            out.print_line(tr("crossroads.legacy.entry", year=event.year, news=news))
            if event.record_id in memories:
                out.print_wrapped(memories[event.record_id])
    if history.living_children:
        names = [c.name for k in history.living_children if (c := world.get_character_by_id(k))]
        out.print_line(tr("writer.children", names=", ".join(names)))
    else:
        out.print_dim(tr("writer.no_children"))
    pupils = {v.student_id for v in history.visits}
    children = pupils.intersection(history.living_children)
    if sim.get_pending_adventure_choices():
        out.print_warning(tr("auto_pause_pending_decision"))
    elif pupils:
        out.print_line(tr("writer.readers", family=len(children), others=len(pupils - children)))
    else:
        out.print_dim(tr("writer.none"))


def _follow_writer(sim: Simulator, ctx: UIContext, authors: list[str]) -> bool:
    for i, key in enumerate(authors, 1):
        actor = sim.world.get_character_by_id(key)
        if not actor:
            raise ValueError("Unknown archive writer")
        label = tr("writer.alive" if actor.alive else "writer.dead", name=actor.name)
        ctx.out.print_line(f"{i}. {label}")
    choice = _get_numeric_choice(tr("writer.pick"), len(authors), ctx, retry=True)
    if choice is None:
        return False
    key = authors[choice]
    history = writer_history(sim, key)
    print_writer_history(sim, ctx, history)
    before = sim.elapsed_days
    if history.writer.alive:
        ctx.out.print_warning(tr("writer.risk"))
        prompt = tr("writer.limit", name=history.writer.name, years=MAX_FOLLOW_YEARS)
        years = _get_numeric_choice(prompt, MAX_FOLLOW_YEARS, ctx, retry=True)
        if years is None:
            return False
        ctx.out.print_dim(tr("writer.tracking", years=years + 1))
        days = follow_writer(sim, key, years + 1)
        history = writer_history(sim, key)
        ctx.out.print_heading(tr("writer.elapsed", days=days))
        print_writer_history(sim, ctx, history, since=before)
    if not history.writer.alive and history.visits:
        if _choose_visit(sim, ctx, list(history.visits)):
            return True
    return sim.elapsed_days != before


def _choose_estate(sim: Simulator, ctx: UIContext, visits: list[EstateVisit]) -> bool:
    world = sim.world
    sources: dict[str, list[EstateVisit]] = {}
    for visit in visits:
        sources.setdefault(visit.artifact_id, []).append(visit)
    for index, (key, plans) in enumerate(sources.items(), 1):
        visit = plans[0]
        keeper = world.get_character_by_id(visit.keeper_id)
        death = world.get_event_by_id(visit.estate_event_id)
        if not keeper or not death:
            raise ValueError("Missing estate records")
        source = tr("estate.source", year=death.year, keeper=keeper.name, site=world.location_name(visit.destination),
                    origin=world.location_name(world.assets.artifacts[key].origin_site_id))
        ctx.out.print_line(f"{index}. {source}")
    selected = _get_numeric_choice(tr("estate.readers"), len(sources), ctx=ctx, retry=True)
    if selected is None:
        return False
    plans = list(sources.values())[selected]
    for index, visit in enumerate(plans, 1):
        reader = world.get_character_by_id(visit.reader_id)
        if reader is None:
            raise ValueError("Missing reader")
        level = tr("estate.full_text") if visit.proficiency >= FULL_TEXT_SCORE else tr("estate.words_only")
        details = tr("estate.plan", name=reader.name, count=visit.words_recognized,
                     score=visit.proficiency, level=level)
        ctx.out.print_line(f"{index}. {details}")
        _print_journey(world, visit, ctx)
    ctx.out.print_warning(tr("estate.risk"))
    choice = _get_numeric_choice(tr("estate.confirm"), len(plans), ctx=ctx, retry=True)
    if choice is None:
        return False
    visit = plans[choice]
    result = copy_estate(sim, visit)
    if isinstance(result, WorldEventRecord):
        _print_note(world, ctx, result)
    else:
        ctx.out.print_line(result.summary_log[0])
        if visit.travel:
            ctx.out.print_dim(tr("watch.window", day=visit.travel.objective_day))
    return True


def _list_studies(world: World, ctx: UIContext, options: list[StudyOption], offset: int = 0) -> None:
    if options:
        ctx.out.print_line(tr("study.rescue_cost" if options[0].rescue_event_id else "study.cost"))
    for index, option in enumerate(options, offset + 1):
        ctx.out.print_line(f"{index}. {_describe_option(world, option)}")
        gloss = "" if option.rescue_event_id else f"   {_gloss(option.reading)}"
        ctx.out.print_dim(f"   {option.reading.text.surface}{gloss}")


def _take_study(sim: Simulator, ctx: UIContext, option: StudyOption) -> bool:
    note = study_inscription(sim, option)
    world = sim.world
    _print_note(world, ctx, note)
    if option.pupil_id and (pupil := world.get_character_by_id(option.pupil_id)):
        reading = reading_for(world, world.assets.artifacts[option.artifact_id], pupil)
        if reading and pupil.alive:
            ctx.out.print_dim(tr("study.after", name=pupil.name, reading=_gloss(reading)))
    if option.survey and any(item.survey_id == note.record_id for item in surveyed_repairs(sim)):
        ctx.out.print_dim(tr("study.repair_ready"))
    return True


def show_studies(sim: Simulator, ctx: UIContext) -> bool:
    out = ctx.out
    out.print_heading(tr("study.menu"))
    _show_history(sim.world, ctx)
    if sim.get_pending_adventure_choices():
        out.print_warning(tr("auto_pause_pending_decision"))
        ctx.inp.pause()
        return False
    studies = study_options(sim)
    options = [s for s in studies if not s.rescue_event_id]
    lessons = [s for s in studies if s.rescue_event_id]
    visits = archive_visits(sim)
    authors = list(writers(sim))
    estates = estate_visits(sim)
    repairs = surveyed_repairs(sim)
    chronicles = has_chronicles(sim)
    if not any((studies, visits, estates, repairs, chronicles)):
        out.print_dim(tr("study.none"))
        if not authors:
            ctx.inp.pause()
            return False
    _list_studies(sim.world, ctx, options)
    if visits:
        out.print_line(f"{len(options) + 1}. " + tr("study.browse"))
    history_index = len(options) + bool(visits)
    if authors:
        out.print_line(f"{history_index + 1}. " + tr("writer.review"))
    estate_index = history_index + bool(authors)
    if estates:
        out.print_line(f"{estate_index + 1}. " + tr("estate.menu"))
    repair_index = estate_index + bool(estates)
    if repairs:
        out.print_line(f"{repair_index + 1}. " + tr("study.repair_menu", quantity=ROAD_SILVER))
    lesson_index = repair_index + bool(repairs)
    _list_studies(sim.world, ctx, lessons, lesson_index)
    archive_index = lesson_index + len(lessons)
    if chronicles:
        out.print_line(f"{archive_index + 1}. " + tr("chronicle.menu"))
    selected = _get_numeric_choice(tr("study.prompt"), archive_index + chronicles, ctx=ctx, retry=True)
    if selected is None:
        return False
    if selected == archive_index:
        return show_chronicles(sim, ctx)
    if selected >= lesson_index:
        return _take_study(sim, ctx, lessons[selected - lesson_index])
    if selected == repair_index:
        return request_survey_repair(sim, ctx, repairs)
    if selected == estate_index:
        return _choose_estate(sim, ctx, estates)
    if selected == history_index:
        return _follow_writer(sim, ctx, authors)
    if selected == len(options):
        return _choose_visit(sim, ctx, visits)
    return _take_study(sim, ctx, options[selected])
