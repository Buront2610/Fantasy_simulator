"""A scholar copies a named edition at the library and brings it home in person."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .protocols import AdventureRunLike
from .results import AdventureStepResult, step_fact_result


def copy_request(run: AdventureRunLike) -> dict[str, str]:
    goal = run.objective
    if (not goal or not goal.study_volume or not goal.evidence_event_id or not run.itinerary
            or run.origin == run.destination or run.member_ids != [run.character_id]):
        raise ValueError("A copyist needs a distant edition and a personal itinerary")
    return dict(publication=goal.study_volume, source=goal.evidence_event_id, library=run.destination)


def copy_on_site(world: Any, run: AdventureRunLike) -> AdventureStepResult:
    request = copy_request(run)
    if (not run.objective or run.objective.status != "active" or not run.itinerary
            or run.itinerary.presence_location_id != run.destination):
        raise ValueError("A copyist must be at the library")
    run.objective.status, run.state = "completed", "returning"
    params = dict(name=run.character_name, destination=world.location_name(run.destination), copy_request=request)
    result = step_fact_result(run, "manuscript_copied", "summary_manuscript_copied", params, severity=2)
    fact, = result.facts
    run._record(fact.description, fact.description)
    causes = (*fact.cause_event_ids, request["source"])
    return replace(result, facts=(replace(fact, cause_event_ids=causes),))
