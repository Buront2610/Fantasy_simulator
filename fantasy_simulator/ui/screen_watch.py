"""Show what a choice led to and let the player wait for one person's next story."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..adventure.detail_projection import adventure_status, local_worksite
from ..assets.models import AssetRef
from ..i18n import tr, tr_term
from ..app.inscription_studies import departure_surveys, rescue_lessons
from ..app.relief import RescueCall, rescue_calls
from ..app.repair_outings import repair_outings
from ..world_event.watch import WatchTarget
from ..app.watch import advance_until_watch, departure_destination, tracked_journeys, watch_summary
from ..world_event.rendering import render_event_record
from ..world_history.repairs import repair_history
from ..world_language.studies import saved_reading
from .distress import dispatch_options, search_news
from .inscription_presenter import lesson_word
from .screen_exploration import outing_effect, request_exploration, request_repair_outing
from .screen_input import _get_numeric_choice
from .screen_simulation import _advance_auto, _simulation_date_label

if TYPE_CHECKING:
    from ..adventure import AdventureObjective, AdventureRun
    from ..app.relief import RescuePlan
    from ..character import Character
    from .screen_simulation import Simulator
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from .ui_context import UIContext


def _condition(actor: Character) -> str:
    if not actor.alive:
        return tr("status_dead")
    return tr(f"injury_status_{actor.injury_status}") if actor.injury_status != "none" else tr("watch.well")


def _target_label(world: World, target: WatchTarget) -> str:
    key = target.target_id
    if target.kind == "location":
        site = world.get_location_by_id(key)
        if site is not None:
            return tr("watch.place", location=world.location_name(key), danger=site.danger,
                      count=len(world.get_characters_at_location(key)))
    actor = world.get_character_by_id(key)
    if actor is None:
        raise ValueError("Missing watch target")
    site_id = world.character_presence_location_id(actor)
    place = world.location_name(site_id) if site_id else tr("watch.transit")
    return tr("watch.person", name=actor.name, age=actor.age, job=tr_term(actor.job),
              location=place, condition=_condition(actor))


def _related(world: World, target: WatchTarget) -> list[str]:
    if target.kind != "character":
        return []
    actor = world.get_character_by_id(target.target_id)
    if actor is None:
        return []
    related = {key for key, tags in actor.relation_tags.items()
               if {"parent", "child", "mentor", "disciple"}.intersection(tags)}
    if actor.spouse_id:
        related.add(actor.spouse_id)
    return [other.name for key in sorted(related) if (other := world.get_character_by_id(key)) is not None]


def _purpose(goal: AdventureObjective | None) -> str:
    if not goal:
        return tr("adventure.purpose_explore")
    if goal.cargo and goal.cargo.repair:
        return tr("watch.repair")
    if goal.study_estate:
        return tr("estate.purpose")
    if goal.study_volume:
        return tr("chronicle.trip")
    if goal.sought_asset:
        return tr("search.goal", item=tr(f"assets.kind_{goal.sought_asset}"))
    return tr(f"adventure.purpose_{goal.purpose}")


def _journey(world: World, run: AdventureRun) -> str:
    goal = run.objective
    purpose = local_worksite(world, run) or _purpose(goal)
    conditions = [tr("watch.member", name=member.name, condition=_condition(member))
                  for key in dict.fromkeys([run.character_id, *run.member_ids])
                  if (member := world.get_character_by_id(key)) is not None]
    outcome = adventure_status(run)
    objective = tr(f"adventure.goal_{goal.status}") if goal else tr("combat_log_unknown")
    if goal and goal.sought_asset:
        if goal.reason == "depleted":
            objective = tr("search.depleted")
        elif run.loot_summary and not run.is_resolved:
            objective = tr("search.bringing")
    if goal and goal.purpose == "rescue" and goal.status in ("rescued", "completed"):
        patient = world.get_character_by_id(goal.target_id or "")
        if patient:
            objective = tr(f"watch.{goal.status}", patient=patient.name, site=world.location_name(run.origin))
    place = world.location_name(run.destination)
    former = departure_destination(world, run)
    if former and former != place:
        place = tr("watch.renamed", current=place, original=former)
    return tr("watch.journey", name=run.character_name, place=place, purpose=purpose,
              objective=objective, outcome=outcome, conditions=", ".join(conditions))


def _dated(world: World, event: WorldEventRecord) -> str:
    text = render_event_record(event, world=world)
    if event.kind == "archive_consulted":
        source = world.get_event_by_id(event.render_params["note_id"])
        if source is not None and event.render_params["taught_root"]:
            word = lesson_word(saved_reading(source), event.render_params["taught_root"])
            text = tr("watch.study", name=event.render_params["name"], reader=source.render_params["reader"], word=word)
        if "recovered_original" in event.render_params:
            key = "study.recovered" if event.render_params["recovered_original"] else "study.already_taken"
            text += " " + tr(key)
    return tr("watch.date", year=event.year, month=event.month, day=event.day, text=text)


def _repair_news(sim: Simulator, run: AdventureRun, number: int | None) -> list[str]:
    world = sim.world
    row = next((r for r in repair_history(world) if r.work.render_params["adventure_id"] == run.adventure_id), None)
    if not row:
        return []
    lines = [_dated(world, row.first_crossing or row.work)]
    if number is not None and not row.first_crossing and row.status == "open":
        offer = next((o for o in repair_outings(sim) if o.reopening_id == row.reopening.record_id), None)
        if offer:
            leader = world.get_character_by_id(offer.plan.leader_id)
            if not leader:
                raise ValueError("Missing traveler for the repaired road")
            lines.append(tr("search.crossing_hint", number=number, name=leader.name, effect=outing_effect(offer),
                            site=world.location_name(offer.plan.destination)))
    return lines


def _search_follow_up(world: World, run: AdventureRun) -> list[str]:
    """Point to the goods that are still in the traveler's hands."""
    goal = run.objective
    if not goal or not goal.sought_asset or goal.status != "completed":
        return []
    owner = AssetRef("character", run.character_id)
    if goal.sought_asset == "moon_silver":
        if world.assets.stocks.get(("moon_silver", owner, owner), 0) > 0:
            return [tr("search.follow_up", action=tr("cargo.menu"))]
    else:
        item = world.assets.artifacts.get(f"artifact:{run.destination}:lore")
        if item and item.custodian == owner and item.inscription_stage:
            return [tr("search.follow_up", action=tr("study.menu"))]
    return []


def _last_journey(sim: Simulator, run: AdventureRun, number: int | None) -> list[str]:
    world = sim.world
    lines = [tr("watch.result", journey=_journey(world, run))]
    lines.extend(_search_follow_up(world, run))
    goal = run.objective
    if goal and goal.purpose == "study":
        note = next((e for key in reversed(run.related_event_ids) if (e := world.get_event_by_id(key))
                    and e.kind in ("archive_consulted", "inscription_studied")), None)
        if note:
            lines.append(_dated(world, note))
    if goal and goal.cargo and goal.cargo.repair:
        lines.extend(_repair_news(sim, run, number))
    if goal and goal.purpose == "rescue":
        lines.extend(search_news(world, run))
        for event in world.get_events_by_kind("adventure_repaired_crossing"):
            if event.record_id in run.related_event_ids:
                lines.append(_dated(world, event))
    return lines


def watch_lines(sim: Simulator, *, number: int | None = None, studies: int | None = None) -> list[str]:
    """Give the last choice, its outcome and the bookmark without consuming any updates."""
    world = sim.world
    info = watch_summary(sim)
    last = world.get_event_by_id(info["last_action_id"]) if info["last_action_id"] else None
    shown = set()
    lines = []
    if last:
        lines.append(tr("watch.last", event=_dated(world, last)))
        run = world.get_adventure_by_id(last.render_params.get("adventure_id", ""))
        if run:
            lines.extend(_last_journey(sim, run, number))
            shown.add(run.adventure_id)
    active = [item for item in info["journeys"] if item["adventure_id"] not in shown]
    for item in active[:2]:
        run = world.get_adventure_by_id(item["adventure_id"])
        if run:
            lines.append(tr("watch.active", journey=_journey(world, run)))
            lines.extend(search_news(world, run))
    if len(active) > 2:
        lines.append(tr("watch.more", count=len(active) - 2))
    if sim.watch_target:
        lines.append(tr("watch.target", name=_target_label(world, sim.watch_target)))
        family = _related(world, sim.watch_target)
        if family:
            lines.append(tr("watch.related", people=", ".join(family[:3])))
        if info["latest_event_id"] and info["latest_event_id"] != info["last_action_id"]:
            event = world.get_event_by_id(info["latest_event_id"])
            if event and (message := _dated(world, event)) not in lines:
                lines.append(message)
    lines.extend(_field_notices(sim, studies))
    calls = rescue_calls(sim)
    for call in calls[:2]:
        lines.append(_notice(world, call))
    if number is not None and any(call.plans for call in calls):
        lines.append(tr("watch.send_hint", number=number))
    return lines


def _field_notices(sim: Simulator, studies: int | None) -> list[str]:
    lines = []
    action = f"[{studies}]" if studies is not None else tr("study.menu")
    for option in departure_surveys(sim):
        reader = sim.world.get_character_by_id(option.reader_id)
        if reader and option.survey:
            lines.append(tr("study.before_leaving", name=reader.name, action=action,
                            destination=sim.world.location_name(option.survey.destination)))
    for lesson in rescue_lessons(sim)[:1]:
        reader = sim.world.get_character_by_id(lesson.reader_id)
        pupil = sim.world.get_character_by_id(lesson.pupil_id or "")
        if reader and pupil:
            lines.append(tr("study.rescue_offer", name=reader.name, pupil=pupil.name, action=action))
    return lines


def _notice(world: World, call: RescueCall) -> str:
    target = world.get_character_by_id(call.target_id)
    if target is None:
        raise ValueError("Unknown rescue target")
    message = tr(f"watch.{call.blocked}") if call.blocked else tr("watch.ready", count=len(call.plans))
    return tr("watch.report", name=target.name, location=world.location_name(call.site_id),
              condition=_condition(target), action=message)


def _rescue_notes(world: World, plan: RescuePlan, leader: Character) -> list[str]:
    lines = []
    if plan.last_crossing_id and (event := world.get_event_by_id(plan.last_crossing_id)):
        lines.append(tr("watch.return_road", event=_dated(world, event)))
    road = plan.road
    if road:
        key = "watch.only_road" if road.outbound_days_saved is None else "watch.shortcut"
        lines.append(tr(key, builder=road.builder, origin=world.location_name(road.origin_id),
                        destination=world.location_name(road.destination_id), days=road.outbound_days_saved))
    if plan.possible_words:
        patient = world.get_character_by_id(plan.target_id)
        if patient is None:
            raise ValueError("Unknown rescue target")
        key = "watch.one_word" if plan.possible_words == 1 else "watch.words"
        lines.append(tr(key, reader=patient.name, pupil=leader.name, count=plan.possible_words))
    return lines


def _send_help(sim: Simulator, ctx: UIContext, calls: list[RescueCall]) -> bool:
    world = sim.world
    plans = []
    for call in calls:
        ctx.out.print_wrapped(_notice(world, call), indent=2)
        for plan in call.plans:
            leader = world.get_character_by_id(plan.leader_id)
            if leader is None:
                raise ValueError("Unknown rescue leader")
            plans.append(plan)
            ctx.out.print_wrapped(tr("watch.plan", index=len(plans), name=leader.name,
                                     origin=world.location_name(plan.origin_id), day=plan.treatment_day,
                                     home=plan.return_day), indent=2)
            for line in _rescue_notes(world, plan, leader):
                ctx.out.print_wrapped(line, indent=5)
    if not plans:
        return False
    return dispatch_options(sim, ctx, calls, plans)


def _pick_target(sim: Simulator, ctx: UIContext, kind: str) -> bool:
    world = sim.world
    keys = [c.char_id for c in world.characters] if kind == "character" else world.location_ids
    options = [WatchTarget(kind, key) for key in keys]
    for index, target in enumerate(options, 1):
        ctx.out.print_line(f"  {index}. {_target_label(world, target)}")
    selected = _get_numeric_choice(tr("watch.pick"), len(options), ctx=ctx, retry=True) if options else None
    if selected is None or sim.watch_target == options[selected]:
        return False
    sim.watch_target = options[selected]
    return True


def _show_update(sim: Simulator, ctx: UIContext, result: dict[str, Any], header: list[str]) -> None:
    labels = [tr("watch.journey_change" if key == "journey" else f"watch.{key}") for key in result["reasons"]]
    ctx.out.print_heading(tr("watch.advanced", days=result["days_advanced"], reasons=" / ".join(labels)))
    for key in result["event_ids"]:
        event = sim.world.get_event_by_id(key)
        if event and (message := _dated(sim.world, event)) not in header:
            ctx.out.print_wrapped(message, indent=2)
    for call in result["changed_calls"]:
        if call["status"] == "closed":
            actor = sim.world.get_character_by_id(call["target_id"])
            if actor:
                ctx.out.print_wrapped(tr("watch.closed", name=actor.name, condition=_condition(actor)), indent=2)
    for item in result["changed_journeys"]:
        run = sim.world.get_adventure_by_id(item["adventure_id"])
        if run:
            journey = _journey(sim.world, run)
            if not any(journey in line for line in header):
                ctx.out.print_wrapped(tr("watch.result", journey=journey), indent=2)


def _window(sim: Simulator) -> tuple[int, str]:
    years = 1 if sim.watch_target or tracked_journeys(sim) else 20
    return sim.world.days_per_year * years, tr("watch.one_year") if years == 1 else tr("watch.years", years=years)


def show_watch(sim: Simulator, ctx: UIContext, *, updates: list[dict[str, Any]] | None = None) -> bool:
    days, limit = _window(sim)
    labels = [tr("watch.next", limit=limit), tr("watch.choose_actor"), tr("watch.choose_site"),
              tr("watch.clear"), tr("advance_auto")]
    calls = rescue_calls(sim)
    labels.append(tr("watch.send" if calls else "watch.no_reports"))
    labels.append(tr("search.open"))
    outings = repair_outings(sim)
    if outings:
        labels.append(tr("search.crossing"))
    for i, label in enumerate(labels, 1):
        ctx.out.print_line(f"  {i}. {label}")
    choice = _get_numeric_choice(tr("watch.pick"), len(labels), ctx=ctx, retry=True)
    if choice == 0:
        result = advance_until_watch(sim, days)
        if updates is None:
            _show_update(sim, ctx, result, watch_lines(sim))
        else:
            updates.append(result)
        return bool(result["days_advanced"])
    if choice in (1, 2):
        return _pick_target(sim, ctx, "character" if choice == 1 else "location")
    if choice == 3 and sim.watch_target is not None:
        sim.watch_target = None
        return True
    if choice == 5:
        return _send_help(sim, ctx, calls)
    if choice == 6:
        return request_exploration(sim, ctx)
    if choice == 7:
        return request_repair_outing(sim, ctx, outings)
    if choice == 4:
        before = sim.elapsed_days
        _advance_auto(sim, ctx=ctx)
        return sim.elapsed_days != before
    return False


def show_watch_header(
    sim: Simulator, ctx: UIContext, number: int, studies: int | None = None, *, update: dict[str, Any] | None = None,
) -> None:
    date = _simulation_date_label(sim, sim.world.year, sim.current_month, sim.current_day)
    paused = bool(sim.get_pending_adventure_choices())
    if not paused:
        _, limit = _window(sim)
        ctx.out.print_dim(tr("watch.hint", date=date, number=number, limit=limit))
        ctx.out.print_dim(tr("watch.focus", number=number))
        if sim.elapsed_days == 0 and sim.adventure_steps_per_year > 0 and not sim.world.active_adventures:
            ctx.out.print_dim(tr("search.day_one", number=number))
    lines = watch_lines(sim, number=None if paused else number, studies=studies)
    for line in lines:
        ctx.out.print_wrapped(line, indent=2)
    if update:
        _show_update(sim, ctx, update, lines)
