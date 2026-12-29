"""Reading and checking directions without giving away a foreign speaker's answer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..app.relief import start_rescue
from ..i18n import tr
from ..world_language.directions import matching_word
from .chronicle_words import language
from .screen_input import _get_numeric_choice

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..app.distress import DistressMessage
    from ..app.relief import RescueCall, RescuePlan
    from ..chronicles.archive import Original
    from ..language.grammar import LanguageGrammar
    from .screen_simulation import Simulator
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from .ui_context import UIContext


def _name(world: World, actor_id: str) -> str:
    actor = world.get_character_by_id(actor_id)
    if not actor:
        raise ValueError("Missing participant in a rescue call")
    return actor.name


def _lines(ctx: UIContext, clauses: tuple[str, ...]) -> None:
    for clause in clauses:
        ctx.out.print_wrapped(clause, indent=4)


def _sign(world: World, site: str, old_name: str) -> str:
    now = world.location_name(site)
    return tr("signal.renamed", old=old_name, now=now) if now != old_name else now


def _pick_road(world: World, message: DistressMessage, plan: RescuePlan, ctx: UIContext) -> str | None:
    reading = next((r for r in message.readings if r.leader_id == plan.leader_id), None)
    if reading:
        site = next(s for s in message.signs if s.site_id == reading.waiting)
        ctx.out.print_success(tr("signal.reading", reader=_name(world, reading.reader_id),
                                 negative=reading.negative, site=_sign(world, site.site_id, site.name)))
    else:
        ctx.out.print_dim(tr("signal.unread"))
    for i, sign in enumerate(message.signs, 1):
        label = _sign(world, sign.site_id, sign.name)
        if sign.current:
            label = tr("signal.now", name=label, current=sign.current)
        ctx.out.print_wrapped(tr("signal.sign", index=i, text=sign.spelling, site=label))
    ctx.out.print_wrapped(tr("signal.effect", early=plan.treatment_day - message.days, normal=plan.treatment_day,
                             late=plan.treatment_day + message.days))
    picked = _get_numeric_choice(tr("signal.choose"), len(message.signs), ctx=ctx, retry=True)
    return message.signs[picked].site_id if picked is not None else None


def dispatch_options(sim: Simulator, ctx: UIContext, calls: list[RescueCall], plans: list[RescuePlan]) -> bool:
    world = sim.world
    letters = [call for call in calls if call.message]
    for i, call in enumerate(letters, len(plans) + 1):
        ctx.out.print_wrapped(tr("signal.open", index=i, name=_name(world, call.target_id)), indent=2)
    ctx.out.print_dim(tr("watch.risk"))
    prompt = tr("signal.dispatch" if letters else "watch.dispatch")
    picked = _get_numeric_choice(prompt, len(plans) + len(letters), ctx=ctx, retry=True)
    if picked is None:
        return False
    if picked < len(plans):
        start_rescue(sim, plans[picked])
        return True
    call = letters[picked - len(plans)]
    message = call.message
    if not message:
        raise ValueError("Missing distress message")
    ctx.out.print_wrapped(tr("signal.header", name=_name(world, call.target_id),
                             place=world.location_name(call.site_id), language=language(world, message.language)))
    _lines(ctx, message.clauses)
    for i, plan in enumerate(call.plans, 1):
        key = "signal.reader" if any(r.leader_id == plan.leader_id for r in message.readings) else "signal.guess"
        ctx.out.print_wrapped(tr(key, index=i, name=_name(world, plan.leader_id),
                                 site=world.location_name(plan.origin_id)))
    leader = _get_numeric_choice(tr("signal.leader"), len(call.plans), ctx=ctx, retry=True)
    if leader is None:
        return False
    plan = call.plans[leader]
    site_id = _pick_road(world, message, plan, ctx)
    if site_id is None:
        return False
    start_rescue(sim, plan, first_exit_id=site_id)
    return True


def _result(world: World, event: WorldEventRecord) -> str:
    proof = event.render_params["road_search"]
    report = world.get_event_by_id(proof["report_id"])
    if not report:
        raise ValueError("Missing original distress message")
    note = report.render_params["distress"]
    found = note["signs"][note["waiting"]]
    chosen = note["signs"][proof["first_exit_id"]]
    count = abs(proof["saved"])
    duration = tr("signal.day" if count == 1 else "signal.days", count=count)
    return tr("signal.early" if proof["saved"] > 0 else "signal.late", name=report.render_params["name"],
              site=found, choice=chosen, days=duration, negative=note["negative"])


def search_news(world: World, run: AdventureRun) -> list[str]:
    goal = run.objective
    if not goal or not goal.first_exit_id:
        return []
    for key in reversed(run.related_event_ids):
        if (event := world.get_event_by_id(key)) and "road_search" in event.render_params:
            return [_result(world, event)]
    if goal.status == "active" and (report := world.get_event_by_id(goal.evidence_event_id or "")):
        if run.destination == report.location_id and run.state != "returning":
            signs = report.render_params["distress"]["signs"]
            return [tr("signal.sent", site=_sign(world, goal.first_exit_id, signs[goal.first_exit_id]))]
        if run.destination != report.location_id:
            return [tr("signal.moved")]
    return [tr("signal.interrupted")]


def show_message(world: World, grammar: LanguageGrammar, item: Original, ctx: UIContext) -> None:
    """Only reached once the physical rescue account has been published."""
    event = item.event
    report = world.get_event_by_id(event.render_params["road_search"]["report_id"])
    if not report:
        raise ValueError("Missing original distress message")
    note = report.render_params["distress"]
    ctx.out.print_wrapped(tr("signal.archive", year=report.year, name=report.render_params["name"],
                             language=language(world, note["language"])))
    _lines(ctx, tuple(note["clauses"]))
    for site, spelling in sorted(note["spellings"].items()):
        name = note["signs"][site]
        if name != spelling:
            ctx.out.print_dim(tr("signal.caption", spelling=spelling, name=name))
    ctx.out.print_wrapped(_result(world, event))
    if change := matching_word(grammar, report, item.tablet, event.year):
        record = world.language_evolution_history[change.cursor - 1]
        ctx.out.print_wrapped(tr("signal.sound", old=change.before, new=change.after,
                                 source=record.source_token, target=record.target_token))
        cause = world.get_event_by_id(record.cause_event_id or "")
        if cause and cause.visibility == "public" and cause.kind == "route_reopened":
            # Use the witness's map. Both endpoints can have new names by the time of excavation.
            names = {**note["signs"], report.location_id: report.render_params.get("location")}
            left = names.get(cause.render_params.get("from_location_id"))
            right = names.get(cause.render_params.get("to_location_id"))
            if left and right:
                route = tr("events.route_reopened.summary", from_location=left, to_location=right)
                ctx.out.print_dim(tr("signal.road", year=cause.year, month=cause.month, day=cause.day, event=route))
