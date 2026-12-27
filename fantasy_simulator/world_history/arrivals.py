"""Recover an actual approach from a journey or two consecutive expedition reports."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable, NamedTuple

if TYPE_CHECKING:
    from ..world_event.models import WorldEventRecord


class Approach(NamedTuple):
    origin: str
    predecessor_id: str | None


def journey_origin(event: WorldEventRecord) -> str | None:
    """An ordinary journey carries both endpoints. A failed departure has no such pair."""
    if event.kind != "journey" or not event.location_id:
        return None
    origin = event.render_params.get("from_location_id")
    if (not isinstance(origin, str) or not origin.strip() or origin == event.location_id
            or event.render_params.get("to_location_id") != event.location_id):
        return None
    return origin


def recorded_approach(
    arrival: WorldEventRecord, history: Iterable[WorldEventRecord],
) -> Approach | None:
    """Identify the last stop on this very trip. A blocked leg leaves its traveller at that stop."""
    origin = journey_origin(arrival)
    if origin:
        return Approach(origin, None)
    if arrival.kind != "adventure_arrived" or len(arrival.cause_event_ids) != 1:
        return None
    # Only the report preceding the arrival can be its source, even if later entries are backdated.
    source = arrival.cause_event_ids[0]
    prior = next((r for r in history if r.record_id == source or r.record_id == arrival.record_id), None)
    if not prior or prior.record_id != source or not prior.location_id or prior.location_id == arrival.location_id:
        return None
    trip = arrival.render_params.get("adventure_id")
    if (not isinstance(trip, str) or not trip.strip() or trip != prior.render_params.get("adventure_id")
            or prior.primary_actor_id != arrival.primary_actor_id or prior.absolute_day >= arrival.absolute_day):
        return None
    return Approach(prior.location_id, prior.record_id) if _consecutive_stops(prior, arrival) else None


def _consecutive_stops(prior: WorldEventRecord, arrival: WorldEventRecord) -> bool:
    step = arrival.render_params.get("step")
    if type(step) is not int or step < 1:
        return False
    if step == 1:
        previous = prior.render_params.get("step", 0)
        return prior.kind == "adventure_started" and type(previous) is int and previous == 0
    previous = prior.render_params.get("step")
    # A verified crossing is recorded after the travel report at the same stop and step.
    return (prior.kind in ("adventure_travel", "adventure_route_blocked", "adventure_repaired_crossing")
            and type(previous) is int and previous == step - 1)
