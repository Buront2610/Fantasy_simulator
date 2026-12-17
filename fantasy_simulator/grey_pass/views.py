"""Read-only, localized projections of the ledger, archive and dated decisions."""

from __future__ import annotations

from ..i18n import get_locale, tr
from . import roads
from .game import Choice, choices
from .model import (
    ABBEY, BRIDGE, COPY, PASS, REGISTER, SILVER, STONE, TOLL, TRIAGE, WINTER, YEAR, GreyPass,
)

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


def map_lines(state: GreyPass) -> list[str]:
    before, now = _passage(state)
    detour = roads.detour_days(state)
    marker = "marker_known" if STONE in state.sources else "marker_guess" if state.candidate else "marker_unknown"
    result = [
        tr("gp.blocked") if state.routes[BRIDGE].blocked else tr("gp.short", days=before),
        tr("gp.toll_road", days=detour), tr("gp.before", before=before, now=now),
        tr("gp." + marker),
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
    return [tr("gp.facts"), tr("gp.fact_sites"), *map_lines(state)[:3], tr("gp.fact_limit")]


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


def _offer(state: GreyPass, option: Choice) -> str:
    due = state.day + option.days
    reason = tr("gp.why." + option.reason)
    if option.plan and option.key in ("freight", "rescue"):
        split = tr("gp.travel_split", travel=roads.days(option.plan.legs), work=option.plan.work)
        reason += f"  {split}"
        if due > (TRIAGE if option.key == "rescue" else WINTER):
            reason += tr("gp.late")
    return tr("gp.offer", number=KEYS[option.key], task=tr("gp.order." + option.key), days=option.days,
              due=due, reason=reason)


def board(state: GreyPass) -> list[str]:
    if state.finished:
        commands = [tr("gp.commands")]
        if state.lesson:
            commands.append(tr("gp.hint.pupil"))
        return commands
    available = choices(state)
    result = [tr("gp.status", day=state.day, remaining=WINTER - state.day)]
    if state.people["patient"].is_dying:
        result.append(tr("gp.urgent"))
    tasks = [tr("gp.task_due", task=tr("gp.order." + key), day=day) for key, day in state.tasks.items()]
    tasks.extend(tr("gp.task_due", task=tr("gp.order." + key), day=trip.arrival + trip.work_days)
                 for key, trip in state.trips.items() if trip.arrival + trip.work_days > state.day)
    if tasks:
        result.append(tr("gp.activity", items=" · ".join(tasks)))
    if not state.candidate:
        result.append(tr("gp.need_clue"))
    elif "grant" in available:
        result.append(tr("gp.need_approval"))
    elif state.routes[BRIDGE].blocked and "start.repair" not in state.events:
        result.append(tr("gp.need_survey"))
    result.extend(_offer(state, option) for option in available.values())
    return [*result, tr("gp.commands")]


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
