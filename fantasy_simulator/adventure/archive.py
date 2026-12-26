"""A journey to an archived reading. The witness and original may already be gone."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .archive_recovery import recover_original
from .results import AdventureStepResult, step_fact_result


def archive_reference(note: Any, root: str, student_id: str) -> dict[str, str]:
    if (not note or note.kind != "inscription_studied" or not isinstance(root, str)
            or root not in note.render_params["words"] or student_id == note.primary_actor_id):
        raise ValueError("A study visit needs an attested word in another reader's note")
    return {
        "note_id": note.record_id, "artifact_id": note.render_params["artifact_id"],
        "taught_root": root, "reader": note.render_params["reader"],
    }


def visit_source(world: Any, run: Any) -> dict[str, str] | None:
    goal = run.objective
    if goal is None or goal.purpose != "study":
        return None
    note = world.get_event_by_id(goal.evidence_event_id)
    evidence = archive_reference(note, goal.study_root, run.character_id)
    if run.destination != note.location_id or not run.itinerary or run.member_ids != [run.character_id]:
        raise ValueError("Visit must take the named student to the archive")
    if goal.study_recovery:
        evidence["recovery_operation"] = goal.study_recovery
    return evidence


def consult_archive(world: Any, run: Any) -> AdventureStepResult | None:
    goal = run.objective
    if goal is None or goal.purpose != "study":
        return None
    if (goal.status != "active" or run.itinerary.presence_location_id != run.destination
            or not world.archive_source):
        raise ValueError("The student must reach this archive to consult the note")
    params: dict[str, Any] = dict(world.archive_source, name=run.character_name,
                                  destination=world.location_name(run.destination))
    recover_original(world.assets, params, run.character_id, run.destination, world.tick)
    goal.status, run.state = "completed", "returning"
    result = step_fact_result(run, "archive_consulted", "summary_archive_consulted", params, severity=2)
    fact, = result.facts
    run._record(fact.description, fact.description)
    return replace(result, facts=(replace(fact, cause_event_ids=(*fact.cause_event_ids, goal.evidence_event_id)),))
