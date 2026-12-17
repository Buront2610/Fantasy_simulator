"""One season of competing orders. Queries never spend a day or choose for the player."""

from __future__ import annotations

from dataclasses import dataclass

from ..assets.ledger import AssetLedger
from ..content.setting_bundle import default_aethoria_bundle
from . import evidence, roads
from .model import (
    BRIDGE, COPY, REGISTER, SOS, STONE, TOLL, TRIAGE, WINTER, YEAR, GreyPass, Reading, Source, Texts,
)


@dataclass(frozen=True)
class Choice:
    key: str
    days: int
    reason: str
    causes: tuple[str, ...]
    plan: roads.Plan | None = None


def new_game(texts: Texts | None = None) -> GreyPass:
    """Capture the authored Khazic forms once; loading never calls the generator."""
    definition = default_aethoria_bundle().world_definition
    words = texts if texts is not None else evidence.compose(definition)
    ledger = AssetLedger()
    evidence.inscribe(ledger, words)
    roads.initial_stock(ledger)
    state = GreyPass(
        words, roads.circuit(definition), evidence.residents(), ledger,
        {COPY: Source(COPY, 280, 300, "closure", copied_from=STONE),
         REGISTER: Source(REGISTER, 300, 300, "toll", attested_site=TOLL)},
        [Reading(300, "clerk", COPY, "same", TOLL, "possible")],
    )
    state.note("slide")
    return state


def _research(state: GreyPass) -> list[Choice]:
    result = []
    elder = state.people["elder"]
    if "start.elder" not in state.events and elder.alive and elder.location_id == state.people["pupil"].location_id:
        result.append(Choice("elder", 2, "local", ("slide",)))
    free = not ({"study", "rub"} & state.tasks.keys()) and evidence.can_read(state)
    if free and "start.study" not in state.events:
        result.append(Choice("study", 4, "language", ("slide",)))
    if state.candidate:
        clue = "study" if "study" in state.events else "elder"
        if free and "start.rub" not in state.events:
            result.append(Choice("rub", 3, "candidate", (clue,)))
        if "start.survey" not in state.events and roads.scout_available(state):
            if STONE in state.sources:
                result.append(Choice("survey", 2, "mark", ("rub",)))
            else:
                result.append(Choice("survey", 5, "search", (clue,)))
    return result


def _dispatch(state: GreyPass, job: str) -> Choice:
    plan = roads.itinerary(state, job)
    reason = "short" if plan.short else "detour"
    causes: tuple[str, ...] = ("repair",) if plan.short else ("slide",)
    if job == "rescue":
        causes += ("sos",)
        reason = "guide_short" if plan.short else "guided"
        if plan.setup:
            reason = "alone"
            causes += ("start.survey",)
    return Choice(job, plan.duration, reason, causes, plan)


def choices(state: GreyPass) -> dict[str, Choice]:
    if state.finished or state.day >= WINTER:
        return {}
    options = _research(state)
    if "supply" not in state.trips:
        plan = roads.itinerary(state, "supply")
        options.extend(Choice(key, plan.duration, key, ("slide",), plan) for key in ("pledge", "deposit"))
    elif "supply" in state.events and "consent" not in state.events:
        options.append(Choice("grant", 1, "release", ("supply",)))
    if "survey" in state.events and roads.authorized_stock(state) and "start.repair" not in state.events:
        options.append(Choice("repair", 2, "ready", ("supply", "consent", "survey")))
    if "freight" not in state.trips:
        options.append(_dispatch(state, "freight"))
    if "sos" in state.events and "rescue" not in state.trips and state.people["patient"].is_dying:
        options.append(_dispatch(state, "rescue"))
    milestones = [*state.tasks.values(), SOS, TRIAGE, WINTER]
    for trip in state.trips.values():
        milestones.extend((trip.itinerary.arrival_tick or 0, trip.arrival + trip.work_days))
    wait = min(day for day in milestones if day > state.day) - state.day
    options.extend((Choice("wait", wait, "next", ()), Choice("watch", WINTER - state.day, "locals", ())))
    return {option.key: option for option in options}


def _start(state: GreyPass, option: Choice, *, delegated: bool = False) -> None:
    key = option.key
    parent = ("watch",) if delegated else ()
    if key in ("pledge", "grant"):
        state.contract.permitted = state.contract.units
        state.note("consent", *option.causes)
        if key == "grant":
            return
    if option.plan:
        job = "supply" if key in ("pledge", "deposit") else key
        roads.depart(state, job, option.plan)
        if job == "supply":
            parent = ("consent",) if key == "pledge" else ()
        key = job
    else:
        state.tasks[key] = state.day + option.days
    operations = (f"load:{key}",) if option.plan and option.plan.quantity else ()
    state.note(f"start.{key}", *option.causes, *parent, eta=state.day + option.days, reason=option.reason,
               operations=operations)


def _tick(state: GreyPass) -> None:
    state.day += 1
    for key, end in list(state.tasks.items()):
        if end != state.day:
            continue
        del state.tasks[key]
        if key == "repair":
            roads.repair(state)
        elif key == "survey":
            state.note(key, f"start.{key}")
        else:
            evidence.investigate(state, key)
    for job, trip in state.trips.items():
        if state.day <= trip.arrival + trip.work_days:
            roads.advance_trip(state, job, trip)
    patient = state.people["patient"]
    if state.day == SOS:
        patient.injury_status = "dying"
        state.note("sos", "slide")
    if state.day == TRIAGE and patient.is_dying:
        patient.alive = False
        state.note("loss", "sos")
    if state.day == WINTER:
        state.note("winter", "freight" if "freight" in state.events else "slide")


def _residents(state: GreyPass) -> None:
    # The council can use a signed contract, never someone else's deposit.
    available = choices(state)
    for job in ("repair", "freight", "rescue"):
        if job in available:
            _start(state, available[job], delegated=True)


def _settle(state: GreyPass) -> None:
    if "freight" not in state.trips:
        state.note("relief", "winter")
        delivery = _dispatch(state, "freight")
        _start(state, Choice("freight", delivery.days, delivery.reason, ("relief",), delivery.plan))
    # Weather marks the deadline, not the disappearance of someone else's property.
    arrivals = [trip.arrival + trip.work_days for trip in state.trips.values()]
    until = max([*arrivals, *state.tasks.values(), state.day])
    while state.day < until:
        _tick(state)
    trade = "repair" if not state.routes[BRIDGE].blocked else "fee"
    state.note("decade", trade, "freight", "rescue" if "rescue" in state.events else "loss",
               year=YEAR + 10, reason="old_market" if trade == "repair" else "tax_market")
    evidence.inherit(state)


def act(state: GreyPass, command: str) -> None:
    """Commit an available order; invalid input is never shorthand for delegation."""
    option = choices(state).get(command)
    if option is None:
        raise ValueError("Order is not available")
    if command == "watch":
        state.note("watch")
        while state.day < WINTER:
            _residents(state)
            _tick(state)
    elif command == "wait":
        for _ in range(option.days):
            _tick(state)
    else:
        _start(state, option)
        _tick(state)
    if state.day >= WINTER:
        _settle(state)
    state.commands.append(command)
