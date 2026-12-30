"""Choose the teacher and see the exact change before committing a day."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..app.teaching import Teaching, teach, teaching_options
from ..chronicles.archive import Archive
from ..i18n import get_locale, tr
from ..world_event.rendering import render_event_record
from ..world_language.teaching import GENERATION
from .chronicle_actions import choose
from .chronicle_presenter import show_deliveries
from .chronicle_words import language

if TYPE_CHECKING:
    from ..world import World
    from .screen_simulation import Simulator
    from .ui_context import UIContext


def _label(world: World, archive: Archive, plan: Teaching) -> str:
    item = archive.originals[plan.source]
    lesson = plan.lesson
    teacher = world.get_character_by_id(plan.teacher_id)
    if not teacher:
        raise ValueError("Missing teacher")
    roots = world._setting_bundle.world_definition.semantic_roots
    root = next(r for r in roots if r.root_key == lesson.root)
    gloss = (root.gloss_ja if get_locale() == "ja" else "") or root.gloss_en
    if lesson.root == "traveller" and item.tablet.frame_key == "annals_arrival_quote":
        speaker = item.event.render_params["name"]
        source = item.event.render_params["arrival_speech"]
        who = "chronicle.visitor_form" if lesson.quoted else "chronicle.local_form"
        origin = source["donor"] if lesson.quoted else item.tablet.language_key
        gloss = tr(who, speaker=speaker, language=language(world, origin), gloss=gloss)
    return tr("chronicle.lesson_label", gloss=gloss, year=item.event.year,
              source=world.location_name(plan.source.site_id),
              original=lesson.original, speaker=teacher.name, site=world.location_name(plan.site),
              language=language(world, lesson.recipient), old=lesson.previous or tr("chronicle.lost"), new=lesson.form)


def choose_lesson(
    sim: Simulator, ctx: UIContext, archive: Archive, *, plans: list[Teaching] | None = None,
) -> bool:
    world = sim.world
    if plans is None:
        plans = teaching_options(sim, archive)
    options = [(plan, _label(world, archive, plan)) for plan in plans]
    if not options:
        ctx.out.print_dim(tr("chronicle.no_lesson"))
        return False
    plan = choose(ctx, tr("chronicle.lesson_choose"), options)
    if not plan:
        return False
    item = archive.originals[plan.source]
    ctx.out.print_line(tr("chronicle.inscribed", surface=item.tablet.surface))
    if plan.delivery:
        show_deliveries(world, archive, {plan.lesson.publication: plan.delivery}, ctx)
    ctx.out.print_wrapped(_label(world, archive, plan))
    if plan.lesson.site:
        ctx.out.print_warning(tr("chronicle.local_lesson", site=world.location_name(plan.site),
                                 language=language(world, plan.lesson.recipient)))
        cost = tr("chronicle.local_lesson_day", years=GENERATION)
    else:
        ctx.out.print_warning(tr("chronicle.lesson_scope", language=language(world, plan.lesson.recipient)))
        cost = tr("chronicle.lesson_day", years=GENERATION)
    if not choose(ctx, cost, [(True, tr("chronicle.lesson_confirm"))]):
        return False
    event = teach(sim, plan)
    ctx.out.print_success(render_event_record(event, world=world))
    ctx.out.print_line(tr("chronicle.inscribed", surface=event.tablets[0].surface))
    return True
