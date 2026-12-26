"""Reading a deceased custodian's effects never conveys ownership."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..assets.models import AssetRef, identifier
from ..world_event.injury import death_subject
from .results import AdventureStepResult, step_fact_result


def estate_reference(ledger: Any, death: Any, operation: str) -> dict[str, str]:
    """A former carrier or the winner of a fatal duel does not establish a reading site."""
    keeper = death_subject(death) if death else None
    receipt = ledger.operations.get(identifier(operation, "estate custody"))
    if (not keeper or not death.location_id or not receipt or receipt.get("kind") != "artifact_move"
            or receipt.get("new_holder") != AssetRef("character", keeper).to_dict()
            or not receipt.get("event_id") or receipt["tick"] > death.absolute_day):
        raise ValueError("No documented custodian at death")
    item = ledger.artifacts.get(receipt.get("artifact_id"))
    if not item or item.kind != "lore_fragment" or not item.inscription_stage or operation not in item.history:
        raise ValueError("Missing inscribed estate original")
    return {
        "estate_event_id": death.record_id, "keeper_id": keeper,
        "artifact_id": item.artifact_id, "custody_operation": operation,
    }


def copy_at_destination(world: Any, run: Any) -> AdventureStepResult:
    """The reading was computed against this step's language and assets, never at dispatch."""
    page = world.estate_page
    run.state = "returning"
    if page is None:
        run.objective.status, run.objective.reason = "invalidated", "unavailable"
        result = step_fact_result(run, "adventure_objective_invalidated", "summary_estate_unavailable",
                                  {"name": run.character_name, "destination": world.location_name(run.destination)})
    else:
        run.objective.status = "completed"
        params, causes = page
        start = run.related_event_ids[0]
        result = step_fact_result(run, "inscription_studied", "summary_estate_recorded",
                                  dict(params, estate_departure_id=start), severity=2)
        fact, = result.facts
        result = replace(result, facts=(replace(fact, cause_event_ids=(*causes, start)),))
    text = result.facts[0].description
    run._record(text, text)
    return result
