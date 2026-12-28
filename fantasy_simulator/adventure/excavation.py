"""An excavation is work at the destination, after the approach and hazards."""

from __future__ import annotations

from typing import Any

from ..chronicles.archive import Archive, Key, Original
from ..chronicles.fieldwork import dig_params
from .results import AdventureStepResult, step_fact_result


def dig_source(world: Any, run: Any) -> Original | None:
    goal = run.objective
    if not goal or not goal.excavation_id or goal.status != "active":
        return None
    if not run.itinerary or run.member_ids != [run.character_id] or run.origin == run.destination:
        raise ValueError("A distant excavation needs its named researcher and route")
    key = Key(goal.excavation_id, run.destination)
    archive = Archive.current(world)
    source = archive.originals.get(key)
    if not source or not source.buried_long_enough(run.year_started) or key in archive.finds:
        raise ValueError("No buried original at this destination")
    return source


def excavate_on_site(world: Any, run: Any) -> AdventureStepResult | None:
    goal = run.objective
    if not goal or not goal.excavation_id:
        return None
    if (goal.status != "active" or not world.dig_source or run.itinerary.presence_location_id != run.destination
            or world.dig_source.key != Key(goal.excavation_id, run.destination)):
        raise ValueError("The excavator must be at the deposit")
    leader = world.get_character_by_id(run.character_id)
    params = dig_params(world.dig_source, leader.name, leader.culture_key)
    goal.status, run.state = "completed", "returning"
    result = step_fact_result(run, "tablet_excavated", "summary_tablet_excavated", params, severity=2)
    fact, = result.facts
    run._record(fact.description, fact.description)
    return result
