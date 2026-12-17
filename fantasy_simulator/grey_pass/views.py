"""Read-only, localized projections of the ledger, archive and dated decisions."""

from __future__ import annotations

from ..i18n import get_locale, tr
from ..ui.decision_board import DecisionBoard, DecisionOffer
from ..world_map.display_width import display_width
from . import roads
from .game import Choice, choices
from .model import (
    ABBEY, BRIDGE, COPY, PASS, REGISTER, SILVER, STONE, TOLL, TRIAGE, WINTER, YEAR, GreyPass,
)

DISPATCH_DEADLINES = {"freight": WINTER, "rescue": TRIAGE}
KEYS = {
    "elder": "1", "study": "2", "rub": "3", "survey": "4", "pledge": "5", "deposit": "6", "grant": "5",
    "repair": "7", "freight": "8", "rescue": "9", "wait": "0", "watch": "w",
}


def _passage(state: GreyPass) -> tuple[int, int]:
    return (roads.days(roads.path(state, PASS, ABBEY, before_slide=True)),
            roads.days(roads.path(state, PASS, ABBEY)))


def _position(state: GreyPass, key: str) -> str:
    trip = state.trips[key]
    track = trip.itinerary
    location = tr("gp." + track.current_site_id)
    if track.active_leg:
        location = tr("gp.travelling", source=location, destination=tr("gp." + track.active_leg.destination))
    due = trip.arrival + trip.work_days
    return tr("gp.where_done" if due <= state.day else "gp.where", name=tr("gp.order." + key),
              place=location, due=due)


def _stock(state: GreyPass) -> list[str]:
    owner, merchant, carrier = map(roads.character, ("owner", "merchant", "carrier"))
    toll, home = roads.site(TOLL), roads.site(PASS)
    stocks = state.assets.stocks
    return [
        tr("gp.stock", origin=stocks.get((SILVER, owner, toll), 0),
           carried=stocks.get((SILVER, owner, carrier), 0), held=stocks.get((SILVER, owner, home), 0)),
        tr("gp.freight_stock", origin=stocks.get((SILVER, merchant, home), 0),
           carried=stocks.get((SILVER, merchant, merchant), 0), fee=int("fee" in state.events),
           delivered=state.assets.operations.get("receipt:freight", {}).get("quantity", 0)),
    ]


def _map_brief(state: GreyPass) -> list[str]:
    """Three short lines for the opening and observer too."""
    before, now = _passage(state)
    bridge = "gp.blocked" if state.routes[BRIDGE].blocked else "gp.short"
    return [
        tr(bridge), tr("gp.toll_road", days=roads.detour_days(state)),
        tr("gp.before", before=before, now=now),
    ]


def _route_diagram(state: GreyPass) -> list[str]:
    """Show the known four-site circuit, not evidence of an unlocated place."""
    bridge = state.routes[BRIDGE]
    # Atlas of connections, not a projection of physical distances. Read the
    # same traversals used by the travel planner and never touch active trips.
    bridge_marker = "×" if bridge.blocked else "→"
    start, end = (tr("gp.map_site." + site) for site in (bridge.from_site_id, bridge.to_site_id))
    rows = [tr("gp.map_schematic"), f"  {start} {bridge_marker} {end}"]
    for leg in roads.detour_legs(state):
        rows.append(tr("gp.map_leg", start=tr("gp.map_site." + leg.origin), end=tr("gp.map_site." + leg.destination),
                       days=roads.days([leg])))
    return rows


def map_lines(state: GreyPass) -> list[str]:
    marker = "marker_known" if STONE in state.sources else "marker_guess" if state.candidate else "marker_unknown"
    result = [
        *_map_brief(state), *_route_diagram(state), tr("gp.map_toll_alias"),
        tr("gp.map_cart_note"), tr("gp." + marker),
    ]
    survey = state.events.get("survey")
    result.append(tr("gp.verified", day=survey.day) if survey else tr("gp.known_road"))
    contract = state.contract
    result.append(tr("gp.contract", permitted=contract.permitted, received=contract.received, used=contract.installed))
    result.extend(_stock(state))
    result.extend(_position(state, key) for key in state.trips)
    return result


def _document(state: GreyPass, asset_id: str) -> list[str]:
    source = state.sources[asset_id]
    title = tr("gp." + {COPY: "copy", STONE: "stone", REGISTER: "register"}[asset_id])
    item = state.assets.artifacts[asset_id]
    result = [
        tr("gp.source", title=title, made=source.made, found=source.found, name=source.name),
        tr("gp.ref", language=item.inscription_language, stage=item.inscription_stage, asset=asset_id),
        "    " + item.inscription,
    ]
    text = state.texts.register if asset_id == REGISTER else state.texts.stone
    if asset_id == COPY:
        if state.lesson:
            for row in text.lines(get_locale())[1:3]:
                result.append("    … " + row.partition(" ")[2])
        result.append("    " + tr("gp.copy_claim"))
    else:
        result.extend("    " + line for line in text.lines(get_locale())[1:])
    return result


def archive(state: GreyPass) -> list[str]:
    """Never traverse copied_from to reveal an unexamined original."""
    result = [tr("gp.archive")]
    for asset_id in state.sources:
        result.extend(_document(state, asset_id))
    accounts = [source.copied_from or source.asset_id for source in state.sources.values()
                if source.account == "closure"]
    result.append(tr("gp.relation", documents=len(accounts), families=len(set(accounts))))
    for reading in state.readings:
        result.append(tr("gp.reading", year=reading.year, reader=tr("gp.person." + reading.reader),
                         level=tr("gp." + reading.confidence), text=tr("gp.interpretation." + reading.interpretation)))
    if state.lesson:
        words = state.texts
        result.append(tr("gp.lexicon", gate=words.valley_gate, acc=words.valley_acc))
        result.append(tr("gp.loan", ridge=words.ridge_gate, loan=words.borrowed))
    result.append(tr("gp.evidence_limit"))
    return result


def lecture(state: GreyPass) -> list[str]:
    """An extra source becomes accessible only when the pupil learned its reading."""
    if not state.finished or state.lesson is None:
        return []
    reading = state.lesson.reading
    material = tr("gp.stone" if reading.source_id == STONE else "gp.copy")
    return [
        tr("gp.lecture"),
        tr("gp.lesson", day=state.lesson.day, source=material),
        *_document(state, reading.source_id),
        tr("gp.read_lesson", words=tr("gp.interpretation." + reading.interpretation)),
        tr("gp.student_answer"),
    ]


def observer(state: GreyPass) -> list[str]:
    return [tr("gp.facts"), tr("gp.fact_sites"), *_map_brief(state), tr("gp.fact_limit")]


def journal(state: GreyPass, start: int = 0) -> list[str]:
    numbers = {key: index + 1 for index, key in enumerate(state.events)}
    rows = [] if start else [tr("gp.journal")]
    for event in list(state.events.values())[start:]:
        key = event.kind
        when = tr("gp.day", day=event.day) if event.year == YEAR else tr("gp.year", year=event.year)
        if key.startswith("start."):
            title = tr("gp.order." + key.removeprefix("start."))
            message = tr("gp.order_start", task=title, reason=tr("gp.why." + event.reason), day=event.eta)
        else:
            message = tr("gp.event." + key)
        cause = " ← " + ", ".join(f"#{numbers[c]}" for c in event.causes) if event.causes else ""
        rows.append(f"#{numbers[key]}  {when}  {message}{cause}")
    return rows


def _paired(left: str, right: str, width: int | None, *, indent: str = "") -> list[str]:
    """Wrap between fields, not inside a duration, a command or its warning."""
    line = f"{left}  {right}"
    if width is not None and display_width(line) > width:
        return [left, indent + right]
    return [line]


def _offer(state: GreyPass, option: Choice) -> DecisionOffer:
    due = state.day + option.days
    reason = tr("gp.why." + option.reason)
    if option.plan and option.key in DISPATCH_DEADLINES:
        split = tr("gp.travel_split", travel=roads.days(option.plan.legs), work=option.plan.work)
        reason += f"  {split}"
        if due > DISPATCH_DEADLINES[option.key]:
            reason += tr("gp.late")
    key = KEYS[option.key]
    task = tr("gp.order." + option.key)
    return DecisionOffer(
        key=key,
        task=task,
        timing=tr("gp.offer_timing", days=option.days, due=due),
        detail=reason,
        plain_action=tr("gp.offer", number=key, task=task, days=option.days, due=due),
    )


def decision_board(state: GreyPass) -> DecisionBoard:
    commands: tuple[str, ...] = (tr("gp.commands"), tr("gp.more_commands"))
    if state.finished:
        if state.lesson:
            commands += (tr("gp.hint.pupil"),)
        return DecisionBoard("", "", (), (), (), commands)
    available = choices(state)
    urgent = tr("gp.urgent") if state.people["patient"].is_dying else ""
    warnings = [urgent] if urgent else []
    # Only compare today's actual itineraries. A repair or a new guide could change tomorrow's options.
    last_departures = [KEYS[key] for key, deadline in DISPATCH_DEADLINES.items()
                       if key in available and state.day + available[key].days == deadline]
    priority_footer = []
    if last_departures:
        keys = " ".join(f"[{key}]" for key in last_departures)
        warnings.append(tr("gp.last_departure", keys=keys))
        priority_footer.append(tr("gp.last_departure_short", keys=keys))
    if len(last_departures) > 1:
        warnings.append(tr("gp.order_limit"))
        priority_footer.append(tr("gp.order_limit_short"))
    tasks = [tr("gp.task_due", task=tr("gp.order." + key), day=day) for key, day in state.tasks.items()]
    tasks.extend(tr("gp.task_due", task=tr("gp.order." + key), day=trip.arrival + trip.work_days)
                 for key, trip in state.trips.items() if trip.arrival + trip.work_days > state.day)
    context = [tr("gp.activity", items=" · ".join(tasks))] if tasks else []
    if not state.candidate:
        context.append(tr("gp.need_clue"))
    elif "grant" in available:
        context.append(tr("gp.need_approval"))
    elif state.routes[BRIDGE].blocked and "start.repair" not in state.events:
        context.append(tr("gp.need_survey"))
    return DecisionBoard(
        status=tr("gp.status", day=state.day, remaining=WINTER - state.day),
        goal=tr("gp.goal"),
        warnings=tuple(warnings),
        context=tuple(context),
        offers=tuple(_offer(state, option) for option in available.values()),
        commands=commands,
        offers_heading=tr("gp.orders"),
        priority_footer=tuple(priority_footer),
        urgent=urgent,
    )


def board(state: GreyPass, *, width: int | None = None) -> list[str]:
    ledger = decision_board(state)
    first, second, *extras = ledger.commands
    commands = [*_paired(first, second, width), *extras]
    if not ledger.status:
        return commands
    result = [*_paired(ledger.status, ledger.goal, width), *ledger.warnings, *ledger.context]
    for offer in ledger.offers:
        result.extend(_paired(offer.plain_action, offer.detail, width, indent="   "))
    return [*result, *commands]


def epilogue(state: GreyPass) -> list[str]:
    if not state.finished:
        return []
    delivered = state.events["freight"].day
    result = [
        tr("gp.epilogue"),
        tr("gp.timely" if delivered <= WINTER else "gp.delayed", day=delivered),
    ]
    if "rescue" in state.events:
        result.append(tr("gp.saved_patient", day=state.events["rescue"].day))
        if BRIDGE in state.trips["rescue"].route_ids:
            travel_days = state.trips["rescue"].arrival - state.events["start.rescue"].day
            detour = roads.detour_days(state)
            result.append(tr("gp.shortened", before=detour, after=travel_days))
    else:
        result.append(tr("gp.lost_patient"))
    if not state.contract.permitted and state.contract.received:
        result.append(tr("gp.not_spent"))
    result.append(tr("gp." + state.events["decade"].reason, loan=state.texts.borrowed))
    if state.lesson:
        source = tr("gp.stone" if state.lesson.reading.source_id == STONE else "gp.copy")
        result.append(tr("gp.school", source=source))
    else:
        result.append(tr("gp.lost_school"))
    result.extend([tr("gp.unknown"), tr("gp.book")])
    return result
