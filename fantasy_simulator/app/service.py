"""Headless application service around the simulation engine."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from typing import Any, Dict, List

from ..assets.roadwork import RepairOrder
from ..adventure import AdventureRun
from ..simulation import Simulator
from ..simulation.choice_receipts import ChoiceRequest
from .archive_visits import archive_visits, consult_copy
from ..world_language.inscriptions import InscriptionChange, compare_inscription
from .estate_visits import copy_estate, estate_visits
from .inscription_studies import study_inscription, study_options
from .exploration import closure_reports, exploration_leaders, exploration_options, start_exploration
from .relief import rescue_calls, start_rescue
from .repair_outings import repair_outings
from .transport_plans import cargo_destinations, cargo_options, start_survey_repair, surveyed_repairs
from ..world_event.watch import WatchTarget
from .watch import advance_until_watch, watch_summary
from .writers import follow_writer, writer_history
from ..world_event.models import WorldEventRecord
from ..world_history.repairs import repair_history
from .contracts import AppCommandResult, ChoiceCommandResult, EventSummaryView, WorldDashboardSnapshot


class FantasyAppService:
    """Small command/view boundary for non-CLI UI adapters."""

    def __init__(self, simulator: Simulator) -> None:
        self._simulator = simulator

    @property
    def simulator(self) -> Simulator:
        return self._simulator

    def dashboard(self, *, recent_event_limit: int = 10) -> WorldDashboardSnapshot:
        world = self._simulator.world
        alive_count = sum(1 for character in world.characters if character.alive)
        deceased_count = len(world.characters) - alive_count
        event_counts = Counter(record.kind for record in world.event_records)
        pending_choices = sum(1 for run in world.active_adventures if run.pending_choice is not None)
        recent_records = sorted(
            world.event_records,
            key=lambda record: (record.year, record.month, record.day, record.absolute_day, record.record_id),
            reverse=True,
        )[:max(0, recent_event_limit)]
        snapshot = WorldDashboardSnapshot(
            world_name=world.name,
            year=world.year,
            month=self._simulator.current_month,
            day=self._simulator.current_day,
            elapsed_days=self._simulator.elapsed_days,
            alive_count=alive_count,
            deceased_count=deceased_count,
            active_adventure_count=len(world.active_adventures),
            pending_choice_count=pending_choices,
            event_counts_by_kind=dict(sorted(event_counts.items())),
            recent_events=[_event_summary(record) for record in recent_records],
        )
        _assert_json_safe(snapshot.to_dict())
        return snapshot

    def handle_command(self, command: Mapping[str, Any]) -> AppCommandResult:
        command_name = _required_command_name(command)
        if command_name == "get_dashboard":
            return self._result(command_name, {"dashboard": self.dashboard().to_dict()})
        if command_name == "advance_years":
            years = _required_non_negative_int(command, "years")
            self._simulator.advance_years(years)
            return self._result(command_name, {"dashboard": self.dashboard().to_dict()})
        if command_name == "advance_days":
            days = _required_non_negative_int(command, "days")
            self._simulator.advance_days(days)
            return self._result(command_name, {"dashboard": self.dashboard().to_dict()})
        if command_name in {"set_watch", "clear_watch", "get_watch", "advance_until_watch"}:
            return self._result(command_name, self._watch(command_name, command))
        if command_name in ("get_exploration_options", "start_exploration"):
            return self._result(command_name, self._exploration(command_name, command))
        if command_name in ("get_rescue_calls", "start_rescue"):
            return self._result(command_name, self._rescue(command_name, command))
        if command_name == "advance_until_decision":
            days = self._simulator.advance_until_decision(_required_non_negative_int(command, "max_days"))
            return self._result(command_name, {"days_advanced": days,
                                               "choices": self._simulator.get_pending_adventure_choices()})
        if command_name == "resolve_adventure_choice":
            return _retryable_choice(self._simulator, command_name, command)
        if command_name in ("get_pending_choices", "get_pending_adventure_choices"):
            return self._result(command_name, {"choices": self._simulator.get_pending_adventure_choices()})
        if command_name in ("get_cargo_options", "estimate_cargo_transport", "start_cargo_transport"):
            return self._result(command_name, self._transport(command_name, command))
        if command_name in ("resolve_choice", "delegate_choice"):
            _apply_short_choice(self._simulator, command_name, command)
            return self._result(command_name, {"choices": self._simulator.get_pending_adventure_choices()})
        if command_name in ("get_inscription_studies", "study_inscription", "consult_copy", "copy_estate",
                            "start_survey_repair"):
            return self._result(command_name, self._studies(command_name, command))
        if command_name in ("get_writer_history", "follow_writer"):
            return self._result(command_name, self._writer(command_name, command))
        if command_name == "get_road_history":
            return self._result(command_name, {"repairs": [r.to_dict() for r in repair_history(self._simulator.world)]})
        if command_name == "get_event_causes":
            record_id = _required_string(command, "record_id")
            causes = [_event_summary(record).to_dict() for record in self._simulator.world.get_event_causes(record_id)]
            effects = [
                _event_summary(record).to_dict()
                for record in self._simulator.world.get_events_caused_by(record_id)
            ]
            return self._result(command_name, {"record_id": record_id, "causes": causes, "effects": effects})
        raise ValueError(f"Unknown app command: {command_name!r}")

    def _exploration(self, name: str, command: Mapping[str, Any]) -> dict[str, Any]:
        sim = self._simulator
        if name == "get_exploration_options":
            if "leader_id" not in command:
                return {"leaders": [{"leader_id": actor.char_id, "origin": actor.location_id, "name": actor.name}
                                    for actor in exploration_leaders(sim)],
                        "repair_outings": [offer.to_dict() for offer in repair_outings(sim)]}
            leader_id = _required_string(command, "leader_id")
            plans = exploration_options(sim, leader_id)
            reports = closure_reports(sim, plans)
            return {"plans": [plan.to_dict() for plan in plans], **({"closure_reports": reports} if reports else {})}
        required = {"command", "target", "plan"}
        if set(command) not in (required, required | {"reopening_id"}) or not isinstance(command["plan"], dict):
            raise ValueError("Expected an exploration plan and target")
        requested = command["plan"]
        options = exploration_options(sim, _required_string(requested, "leader_id"))
        plan = next((p for p in options if _matches_offer(p.to_dict(), requested)), None)
        if plan is None:
            raise ValueError("Stale or invalid exploration plan")
        if "reopening_id" in command:
            ref = _required_string(command, "reopening_id")
            if not any(item.reopening_id == ref and item.plan == plan for item in repair_outings(sim)):
                raise ValueError("Stale or invalid reopening for this exploration")
        run = start_exploration(sim, plan, _required_string(command, "target"))
        return {"adventure_id": run.adventure_id}

    def _rescue(self, name: str, command: Mapping[str, Any]) -> dict[str, Any]:
        calls = rescue_calls(self._simulator)
        if name == "get_rescue_calls":
            return {"calls": [call.to_dict() for call in calls]}
        if (set(command) - {"first_exit_id"} != {"command", "plan"} or not isinstance(command["plan"], dict)
                or ("first_exit_id" in command and not isinstance(command["first_exit_id"], str))):
            raise ValueError("Expected a rescue plan")
        requested = command["plan"]
        plans = (p for call in calls for p in call.plans)
        plan = next((p for p in plans if _matches_offer(p.to_dict(), requested)), None)
        if plan is None:
            raise ValueError("Stale or invalid rescue plan")
        run = start_rescue(self._simulator, plan, first_exit_id=command.get("first_exit_id"))
        return {"adventure_id": run.adventure_id}

    def _watch(self, name: str, command: Mapping[str, Any]) -> dict[str, Any]:
        sim = self._simulator
        if name == "advance_until_watch":
            return advance_until_watch(sim, _required_non_negative_int(command, "max_days"))
        if name == "set_watch":
            sim.watch_target = WatchTarget.from_dict(command.get("target"), sim.world)
        if name == "clear_watch":
            sim.watch_target = None
        return watch_summary(sim)

    def _writer(self, name: str, command: Mapping[str, Any]) -> dict[str, Any]:
        sim = self._simulator
        key = _required_string(command, "writer_id")
        days = 0
        if name == "follow_writer":
            if set(command) != {"command", "writer_id", "max_years", "automatic"} or command["automatic"] is not True:
                raise ValueError("Following a writer requires explicit automatic progression")
            days = follow_writer(sim, key, _required_non_negative_int(command, "max_years"))
        return {"days_advanced": days, "year": sim.world.year, "choices": sim.get_pending_adventure_choices(),
                **writer_history(sim, key).to_dict()}

    def _studies(self, name: str, command: Mapping[str, Any]) -> dict[str, Any]:
        sim = self._simulator
        if name in ("consult_copy", "copy_estate"):
            result = _visit_command(sim, name, command)
            if isinstance(result, WorldEventRecord):
                return {"record_id": result.record_id, "days_advanced": 1,
                        "choices": sim.get_pending_adventure_choices()}
            return {"adventure_id": result.adventure_id, "days_advanced": 0}
        if name == "start_survey_repair":
            if set(command) - {"cautious_work"} != {"command", "offer"}:
                raise ValueError("Expected a single survey repair offer")
            offer = next((v for v in surveyed_repairs(sim) if _matches_offer(v.to_dict(), command["offer"])), None)
            if offer is None:
                raise ValueError("Unknown or stale survey repair")
            run = start_survey_repair(sim, offer, cautious_work=command.get("cautious_work", False))
            return {"adventure_id": run.adventure_id, "days_advanced": 0}
        options = study_options(sim)
        if name == "get_inscription_studies":
            return {"notes": _study_records(sim), "options": [o.to_dict() for o in options], "cost_days": 1,
                    "estates": [v.to_dict() for v in estate_visits(sim)],
                    "repairs": [v.to_dict() for v in surveyed_repairs(sim)],
                    "visits": [v.to_dict() for v in archive_visits(sim)], **_archive_history(sim)}
        if set(command) != {"command", "option"}:
            raise ValueError("Expected a single study option")
        selected = next((o for o in options if _matches_offer(o.to_dict(), command["option"])), None)
        if selected is None:
            raise ValueError("Unknown or stale study option")
        note = study_inscription(sim, selected)
        return {"record_id": note.record_id, "days_advanced": 1, "choices": sim.get_pending_adventure_choices()}

    def _transport(self, name: str, command: Mapping[str, Any]) -> dict[str, Any]:
        sim = self._simulator
        if name == "get_cargo_options":
            if sim.adventure_steps_per_year <= 0:
                return {"loads": [], "disabled": True}
            loads = []
            for actor, resource, source, quantity in cargo_options(sim.world):
                sites, repairs = cargo_destinations(sim.world, actor, resource, quantity)
                loads.append({
                    "carrier_id": actor.char_id, "resource": resource, "source_kind": source, "maximum": quantity,
                    "destinations": sites,
                    "repairs": [sim.preview_road_repair(actor, r).to_dict() for r in repairs
                                if r.destination != actor.location_id],
                    "local_repairs": [sim.preview_road_repair(actor, r).to_dict() for r in repairs
                                      if r.destination == actor.location_id],
                })
            return {"loads": loads}
        carrier_id = _required_string(command, "carrier_id")
        destination = _required_string(command, "destination")
        order = RepairOrder.from_dict(command["repair"]) if command.get("repair") is not None else None
        if order and order.destination != destination:
            raise ValueError("Order and delivery destinations differ")
        if name == "estimate_cargo_transport":
            if order is None:
                return {"transport": sim.estimate_cargo_transport(carrier_id, destination).to_dict()}
            actor = sim.world.get_character_by_id(carrier_id)
            if actor is None:
                raise ValueError("Unknown carrier")
            return sim.preview_road_repair(actor, order).to_dict()
        allowed = {"command", "carrier_id", "destination", "resource", "quantity", "source_kind", "repair"}
        if command.keys() - allowed:
            raise ValueError("Unknown cargo field")
        run = sim.start_cargo_transport(
            carrier_id, destination, _required_string(command, "resource"),
            _required_non_negative_int(command, "quantity"),
            source_kind=_required_string(command, "source_kind"), repair=order,
        )
        return {"adventure_id": run.adventure_id}

    def _result(self, command_name: str, data: Dict[str, Any]) -> AppCommandResult:
        result = AppCommandResult(ok=True, command=command_name, data=data)
        _assert_json_safe(result.to_dict())
        return result


def _study_records(sim: Simulator) -> list[dict[str, Any]]:
    notes = []
    current: dict[str, tuple[str | None, tuple[InscriptionChange, ...]]] = {}
    for note in sim.world.get_events_by_kind("inscription_studied"):
        params = note.render_params
        key = params["artifact_id"]
        if key not in current:
            current[key] = compare_inscription(sim.world, sim.world.assets.artifacts[key])
        modern, changes = current[key]
        notes.append({
            "site_name_at_study": params.get("site_name_at_study"),
            "site_name_now": sim.world.location_name(note.location_id or ""),
            "modern_surface": modern, "modern_year": sim.world.year,
            "language_changes": [change.to_dict() for change in changes],
            "record_id": note.record_id, "reader_id": note.primary_actor_id, "site_id": note.location_id,
            "year": note.year, "month": note.month, "day": note.day, "artifact_id": params["artifact_id"],
            "surface": params["original"]["surface"], "words": list(params["words"]),
            "proficiency": params["proficiency"], "pupil_ids": list(note.secondary_actor_ids),
            "taught_root": params["taught_root"],
            **({"rescue_event_id": params["rescue_event_id"]} if "rescue_event_id" in params else {}),
            "survey": dict(params["survey"]) if params["survey"] else None,
            "clue_root": params.get("clue_root"), "arrival_id": params.get("arrival_id"),
            **({"approach_id": params["approach_id"]} if "approach_id" in params else {}),
            "causes": list(note.cause_event_ids),
            **({k: params[k] for k in ("estate_event_id", "keeper_id")} if "estate_event_id" in params else {}),
        })
    return notes


def _matches_offer(current: dict[str, Any], submitted: object) -> bool:
    """Compare a returned JSON offer. Python equality alone treats True, 1 and 1.0 as equal."""
    return (isinstance(submitted, dict) and current == submitted
            and json.dumps(current, sort_keys=True) == json.dumps(submitted, sort_keys=True))


def _visit_command(sim: Simulator, name: str, command: Mapping[str, Any]) -> AdventureRun | WorldEventRecord:
    if name == "copy_estate":
        if set(command) != {"command", "visit"}:
            raise ValueError("Expected one estate visit")
        estate = next((v for v in estate_visits(sim) if _matches_offer(v.to_dict(), command["visit"])), None)
        if estate is None:
            raise ValueError("Unknown or stale estate visit")
        return copy_estate(sim, estate)
    if set(command) != {"command", "visit", "word"}:
        raise ValueError("Expected an archive visit and one word")
    visit = next((v for v in archive_visits(sim) if _matches_offer(v.to_dict(), command["visit"])), None)
    if visit is None:
        raise ValueError("Unknown or stale archive visit")
    word = None if command["word"] is None else _required_string(command, "word")
    return consult_copy(sim, visit, word)


def _archive_history(sim: Simulator) -> dict[str, Any]:
    visits = [
        {"record_id": r.record_id, "note_id": r.render_params["note_id"],
         "student_id": r.primary_actor_id, "taught_root": r.render_params["taught_root"],
         "recovered_original": r.render_params.get("recovered_original")}
        for r in sim.world.get_events_by_kind("archive_consulted")
    ]
    return {"learned": [v for v in visits if v["taught_root"] is not None],
            "revisits": [v for v in visits if v["taught_root"] is None]}


def _event_summary(record: WorldEventRecord) -> EventSummaryView:
    actor_ids: List[str] = []
    if record.primary_actor_id:
        actor_ids.append(record.primary_actor_id)
    actor_ids.extend(record.secondary_actor_ids)
    return EventSummaryView(
        record_id=record.record_id,
        kind=record.kind,
        year=record.year,
        month=record.month,
        day=record.day,
        description=record.description,
        severity=record.severity,
        actor_ids=actor_ids,
        location_id=record.location_id,
        cause_event_ids=list(record.cause_event_ids),
    )


def _retryable_choice(sim: Simulator, name: str, command: Mapping[str, Any]) -> ChoiceCommandResult:
    try:
        request = ChoiceRequest.parse({key: value for key, value in command.items() if key != "command"})
    except ValueError:
        return ChoiceCommandResult(False, name, error="invalid_request", status="rejected", revision=sim.state_revision)
    result = sim.apply_choice_request(request)
    if isinstance(result, str):
        conflict = result in {"stale_revision", "stale_choice", "command_id_reused"}
        return ChoiceCommandResult(False, name, error=result, status="conflict" if conflict else "rejected",
                                   revision=sim.state_revision)
    return ChoiceCommandResult(True, name, {"record_ids": [result.record_id]}, revision=result.revision)


def _apply_short_choice(sim: Simulator, name: str, command: Mapping[str, Any]) -> None:
    fields = {"command", "adventure_id"}
    if name == "resolve_choice":
        fields.add("option")
    choice_id = None
    revision = None
    if set(command) != fields:
        if set(command) != fields | {"choice_id", "expected_revision"}:
            raise ValueError("Expected both choice_id and expected_revision and no additional fields")
        choice_id = _required_string(command, "choice_id")
        revision = _required_non_negative_int(command, "expected_revision")
    adventure_id = _required_string(command, "adventure_id")
    option = _required_string(command, "option") if name == "resolve_choice" else None
    if not sim.resolve_adventure_choice(adventure_id, option, choice_id=choice_id, expected_revision=revision):
        raise ValueError("Adventure or choice is not available")


def _required_command_name(command: Mapping[str, Any]) -> str:
    return _required_string(command, "command")


def _required_string(command: Mapping[str, Any], field_name: str) -> str:
    value = command.get(field_name)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _required_non_negative_int(command: Mapping[str, Any], field_name: str) -> int:
    value = command.get(field_name)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


def _assert_json_safe(payload: Dict[str, Any]) -> None:
    json.dumps(payload, ensure_ascii=False, sort_keys=True)
