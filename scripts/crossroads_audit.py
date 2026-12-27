"""Replay every offered Crossroads road and delegation from the actual survey choices."""

from __future__ import annotations

import argparse
import json
import platform
from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterator

from fantasy_simulator.adventure.constants import CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY, CHOICE_RETREAT
from fantasy_simulator.app.crossroads import (
    OPENING_DAYS, new_crossroads, opening_repairs, opening_surveys, opening_work_orders, send_mira,
)
from fantasy_simulator.app.transport_plans import start_survey_repair
from fantasy_simulator.app.inscription_studies import study_inscription
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.i18n import set_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_history.repairs import repair_history

POLICIES = (CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY, CHOICE_RETREAT)
SURVEYS = ((), ("tess",), ("ivo",), ("tess", "ivo"), ("ivo", "tess"))
EVENTS = {
    "adventure_road_repaired", "adventure_repaired_crossing", "adventure_repair_cancelled",
    "adventure_injured", "adventure_death", "adventure_cargo_returned", "adventure_cargo_missing",
    "adventure_retreated", "route_reopened",
}


def survey_path(readers: tuple[str, ...]) -> Simulator:
    sim = new_crossroads()
    for reader in readers:
        option, = [o for o in opening_surveys(sim) if o.reader_id == reader]
        study_inscription(sim, option)
    return sim


def _finish(sim: Simulator, end: int, shipment: str | None, policy: str | None) -> list[dict[str, Any]]:
    answers = []
    while sim.elapsed_days < end:
        for choice in sim.get_pending_adventure_choices():
            key = choice["adventure_id"]
            answer = policy if key == shipment else None
            answers.append({
                "tick": sim.elapsed_days, "actor": choice["character_id"],
                "default": choice["default_option"], "answer": answer,
            })
            if not sim.resolve_adventure_choice(key, answer):
                raise ValueError("Requested policy was unavailable")
        sim.advance_until_decision(end - sim.elapsed_days)
    return answers


def _outcome(sim: Simulator, start: int) -> dict[str, Any]:
    world = sim.world
    events = [
        [e.absolute_day - start, e.kind, e.primary_actor_id, e.render_params.get("route_id")]
        for e in world.event_records if e.absolute_day > start and e.kind in EVENTS
    ]
    silver = sum(n for (kind, owner, _), n in world.assets.stocks.items()
                 if kind == "moon_silver" and owner == AssetRef("character", "mira"))
    return {
        "events": events, "private_silver": silver,
        "outcomes": {run.character_id: run.outcome for run in world.completed_adventures},
        "still_away": [run.character_id for run in world.active_adventures],
        "repairs": [
            {"route": h.reopening.render_params["route_id"], "day": h.work.absolute_day - start,
             "witness": h.first_crossing.primary_actor_id if h.first_crossing else None, "loans": len(h.loans)}
            for h in repair_history(world)
        ],
    }


def _opening_trips(
    sim: Simulator, start: int, dispatched: dict[str, str], handoff: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """Follow the same assignments past the handoff, even if a courier takes another job."""
    outcomes = {trip.adventure_id: trip.outcome for trip in sim.world.completed_adventures}
    returns = {
        event.render_params.get("adventure_id"): event.absolute_day - start
        for event in sim.world.get_events_by_kind("adventure_cargo_returned")
        if event.absolute_day > start
    }
    return {
        key: {
            "character_id": leader,
            "pending_at_handoff": key in handoff,
            "outcome_after_year": outcomes.get(key),
            "cargo_return_day": returns.get(key),
        }
        for key, leader in dispatched.items()
    }


def measure(
    sim: Simulator, route: str | None, policy: str | None, *, cautious_work: bool = False,
) -> dict[str, Any]:
    """Use one fresh or restored post-survey world, and replay the first pause independently."""
    start = sim.elapsed_days
    end = start + OPENING_DAYS
    notes = [e for e in sim.world.get_events_by_kind("inscription_studied") if e.render_params["survey"]]
    row: dict[str, Any] = {
        "python": platform.python_version(), "dispatch_tick": start, "route": route, "policy": policy,
        "surveys": [e.primary_actor_id for e in notes], "clues": [e.render_params["clue_root"] for e in notes],
    }
    shipment = None
    if route is None and cautious_work:
        raise ValueError("A survey order needs a road")
    if route is not None:
        plans = opening_repairs(sim)
        plan, = [p for p in plans if p.order.route_id == route]
        row["forecast"] = plan.to_dict()
        if cautious_work:
            offer, = [o for o in opening_work_orders(sim, plans) if o.forecast.order == plan.order]
            row["cautious_work"] = offer.cautious_work.to_dict(plan)
            row["survey_id"] = offer.survey_id
            shipment = start_survey_repair(sim, offer, cautious_work=True).adventure_id
        else:
            shipment = send_mira(sim, plan.order).adventure_id
    dispatched = {trip.adventure_id: trip.character_id for trip in sim.world.active_adventures}
    sim.advance_until_decision(OPENING_DAYS)
    saved = sim.to_dict()
    replay = Simulator.from_dict(deepcopy(saved))
    row["roundtrip"] = replay.to_dict() == saved
    row["answers"] = _finish(sim, end, shipment, policy)
    _finish(replay, end, shipment, policy)
    row.update(_outcome(sim, start))
    handoff = {trip.adventure_id: trip.character_id for trip in sim.world.active_adventures}
    row["later_trips_at_handoff"] = {key: leader for key, leader in handoff.items() if key not in dispatched}
    row["matched"] = sim.to_dict() == replay.to_dict()
    sim.advance_days(360)
    replay.advance_days(360)
    row["continued"] = sim.to_dict() == replay.to_dict()
    row["opening_trips"] = _opening_trips(sim, start, dispatched, handoff)
    return row


def trials(pilot: bool) -> Iterator[dict[str, Any]]:
    for readers in (SURVEYS[:3] if pilot else SURVEYS):
        initial = survey_path(readers)
        plans = opening_repairs(initial)
        selected = plans[-1:] if pilot else plans
        orders = [(p.order.route_id, False) for p in selected]
        orders.extend((o.forecast.order.route_id, True) for o in opening_work_orders(initial, selected))
        snapshot = initial.to_dict()
        for route, cautious in orders:
            delegated = measure(Simulator.from_dict(deepcopy(snapshot)), route, None, cautious_work=cautious)
            yield delegated
            # A journey may not offer a decision. Do not count three hypothetical choices.
            if not pilot and any(a["actor"] == "mira" for a in delegated["answers"]):
                for policy in POLICIES:
                    yield measure(Simulator.from_dict(deepcopy(snapshot)), route, policy, cautious_work=cautious)
        yield measure(initial, None, None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New JSON Lines file")
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    set_locale("ja")
    totals: Counter[str] = Counter()
    with args.output.open("x", encoding="utf-8") as stream:
        for row in trials(args.pilot):
            print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
            totals["runs"] += 1
            totals["cautious_orders"] += int("cautious_work" in row)
            totals["matched"] += int(all(row[k] for k in ("roundtrip", "matched", "continued")))
            totals["repairs"] += len(row["repairs"])
            totals["witnessed"] += sum(bool(h["witness"]) for h in row["repairs"])
    print(json.dumps(totals))
    if totals["matched"] != totals["runs"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
