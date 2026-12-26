"""Follow receipts into later journeys even after the original party has left the chronicle."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable

from ..language.loan_history import loan_at
from ..world_event.models import WorldEventRecord

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..language.loan_history import Loan
    from ..language.state import LanguageEvolutionRecord
    from ..world import World


def first_crossings(records: Iterable[WorldEventRecord]) -> dict[str, WorldEventRecord]:
    """One witness per reopening. The builder's own return is not a second party."""
    witnesses: dict[str, WorldEventRecord] = {}
    for record in records:
        if record.kind != "adventure_repaired_crossing":
            continue
        opening = record.render_params.get("reopening_id")
        if (isinstance(opening, str) and opening in record.cause_event_ids
                and record.primary_actor_id != record.render_params.get("builder_id")):
            witnesses.setdefault(opening, record)
    return witnesses


def repair_decisions(records: Iterable[WorldEventRecord], missions: set[str]) -> dict[str, WorldEventRecord]:
    """Keep the last decision on each successful work order, even with a fight before the receipt."""
    choices = {}
    for record in records:
        if record.kind == "adventure_choice":
            mission = record.render_params.get("adventure_id")
            if isinstance(mission, str) and mission in missions:
                choices[mission] = record
    return choices


@dataclass(frozen=True)
class RepairHistory:
    work: WorldEventRecord
    reopening: WorldEventRecord
    decision: WorldEventRecord | None
    first_crossing: WorldEventRecord | None
    status: str
    loans: tuple[LanguageEvolutionRecord, ...]
    survey: WorldEventRecord | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "work": self.work.to_dict(), "reopening": self.reopening.to_dict(), "status": self.status,
            "decision": self.decision.to_dict() if self.decision else None,
            "first_crossing": self.first_crossing.to_dict() if self.first_crossing else None,
            "loans": [loan.to_dict() for loan in self.loans],
            "survey": self.survey.to_dict() if self.survey else None,
        }


def _road_status(world: World, opening: WorldEventRecord, latest: dict[str, str]) -> str:
    key = opening.render_params["route_id"]
    endpoints = {opening.render_params.get(field) for field in ("from_location_id", "to_location_id")}
    route = next((route for route in world.routes if route.route_id == key), None)
    if route is None or endpoints != {route.from_site_id, route.to_site_id}:
        return "unknown"
    if route.blocked:
        return "blocked"
    return "open" if latest.get(key) == opening.record_id else "reopened"


def repair_history(world: World) -> list[RepairHistory]:
    """Return actual work in event order, with evidence from that opening only."""
    receipts = {op["event_id"] for op in world.assets.operations.values() if op["kind"] == "road_repair"}
    works = {event.record_id: event for event in world.get_events_by_kind("adventure_road_repaired")
             if event.record_id in receipts}
    if not works:
        return []
    missions = {work.render_params["adventure_id"] for work in works.values()}
    choices = repair_decisions(world.get_events_by_kind("adventure_choice"), missions)
    witnesses = first_crossings(world.get_events_by_kind("adventure_repaired_crossing"))
    openings = world.get_events_by_kind("route_reopened")
    latest = {e.render_params["route_id"]: e.record_id for e in openings if "route_id" in e.render_params}
    loans: dict[str, list[LanguageEvolutionRecord]] = {}
    for change in world.language_evolution_history:
        if change.kind == "borrowing":
            loans.setdefault(change.cause_event_id, []).append(change)
    rows = []
    for opening in openings:
        for cause in opening.cause_event_ids:
            if cause in works:
                work = works[cause]
                survey_id = work.render_params.get("survey_id")
                rows.append(RepairHistory(
                    work, opening, choices.get(work.render_params["adventure_id"]), witnesses.get(opening.record_id),
                    _road_status(world, opening, latest), tuple(loans.get(opening.record_id, ())),
                    world.get_event_by_id(survey_id) if survey_id else None,
                ))
    return rows


@dataclass(frozen=True)
class SurvivingLoan:
    work: WorldEventRecord
    transfer: Loan
    current_form: str


def surviving_road_word(world: World, grammar: LanguageGrammar, change: Loan) -> SurvivingLoan | None:
    """Find the last documented road repair that carried the displaced word elsewhere."""
    if change.previous is None:
        return None
    records = grammar.history.history
    for index in reversed(range(change.cursor - 1)):
        earlier = records[index]
        if (earlier.kind != "borrowing" or earlier.cause_key != "road_repaired"
                or earlier.payload["root_key"] != change.previous.root_key
                or earlier.payload["source_language_key"] != change.previous.language_key):
            continue
        transfer = loan_at(grammar, index + 1)
        if not transfer.carries(change.previous):
            continue
        current = transfer.surviving_form(grammar, world.year)
        if current is None:
            continue
        for row in repair_history(world):
            if row.reopening.record_id == earlier.cause_event_id and earlier in row.loans:
                return SurvivingLoan(row.work, transfer, current)
    return None
