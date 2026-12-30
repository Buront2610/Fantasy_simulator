"""A journey to an archived reading. The witness and original may already be gone."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .archive_recovery import recover_original
from .estate import copy_at_destination, estate_reference
from .results import AdventureStepResult, step_fact_result
from .scribes import copy_on_site


def archived_words(note: Any) -> frozenset[str]:
    """The guest annotates one word on the holder's text. The rest of their knowledge stays private."""
    params = note.render_params
    if "rescue_event_id" in params:
        return frozenset((params["taught_root"],))
    return frozenset(params["words"])


def archive_reference(
    note: Any, root: str | None, student_id: str, recovery: str | None = None,
) -> dict[str, Any]:
    if (not note or note.kind != "inscription_studied" or student_id == note.primary_actor_id
            or (root is None and not recovery)
            or (root is not None and (not isinstance(root, str) or root not in archived_words(note)))):
        raise ValueError("A study visit needs an attested word or a family original")
    return {
        "note_id": note.record_id, "artifact_id": note.render_params["artifact_id"],
        "taught_root": root, "reader": note.render_params["reader"],
        **({"recovery_operation": recovery} if recovery else {}),
    }


def visit_source(world: Any, run: Any) -> dict[str, Any] | None:
    goal = run.objective
    if goal is None or goal.purpose != "study" or goal.study_volume:
        return None
    note = world.get_event_by_id(goal.evidence_event_id)
    if goal.study_estate:
        evidence = estate_reference(world.assets, note, goal.study_estate)
    else:
        evidence = archive_reference(note, goal.study_root, run.character_id, goal.study_recovery)
    if run.destination != note.location_id or not run.itinerary or run.member_ids != [run.character_id]:
        raise ValueError("Visit must take the named student to the archive")
    return evidence


def consult_archive(world: Any, run: Any) -> AdventureStepResult | None:
    goal = run.objective
    if goal is None or goal.purpose != "study":
        return None
    if goal.study_volume:
        return copy_on_site(world, run)
    if (goal.status != "active" or run.itinerary.presence_location_id != run.destination
            or not world.archive_source):
        raise ValueError("The student must reach this archive to consult the note")
    if goal.study_estate:
        return copy_at_destination(world, run)
    params: dict[str, Any] = dict(world.archive_source, name=run.character_name,
                                  destination=world.location_name(run.destination))
    recover_original(world.assets, params, run.character_id, run.destination, world.tick)
    goal.status, run.state = "completed", "returning"
    key = "summary_archive_consulted" if goal.study_root else "summary_archive_revisited"
    result = step_fact_result(run, "archive_consulted", key, params, severity=2)
    fact, = result.facts
    run._record(fact.description, fact.description)
    return replace(result, facts=(replace(fact, cause_event_ids=(*fact.cause_event_ids, goal.evidence_event_id)),))
