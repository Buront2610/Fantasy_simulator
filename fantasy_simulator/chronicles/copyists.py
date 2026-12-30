"""The expedition's book belongs to the home library only upon a safe return."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .circulation import verify_copy

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from .archive import Archive

DEPARTURE = "events.manuscript_departure.summary"
PICKUP = "events.manuscript_copied.summary"
RETURN = "events.manuscript_returned.summary"


def _manifest(pickup: WorldEventRecord, home: str) -> dict[str, Any]:
    request = pickup.render_params["copy_request"]
    cargo = dict(publication=request["publication"], source=request["source"], transcription=pickup.record_id)
    return dict(manuscript=cargo, from_location_id=pickup.location_id, to_location_id=home)


def deposit_on_return(world: World, event: WorldEventRecord) -> WorldEventRecord:
    if event.summary_key != RETURN:
        return event
    run = world.get_adventure_by_id(event.render_params.get("adventure_id", ""))
    if (not run or not run.objective or not run.objective.study_volume or run.objective.status != "completed"
            or run.outcome != "safe_return" or not run.itinerary or run.itinerary.presence_location_id != run.origin
            or event.location_id != run.origin or event.primary_actor_id != run.character_id):
        raise ValueError("The copyist has not returned safely")
    for record_id in reversed(run.related_event_ids):
        source = world.get_event_by_id(record_id)
        if source and source.kind == "manuscript_copied":
            params = {**event.render_params, **_manifest(source, run.origin)}
            causes = list(dict.fromkeys([*event.cause_event_ids, source.record_id]))
            return replace(event, render_params=params, cause_event_ids=causes)
    raise ValueError("Found no transcription for the returning copyist")


class CopyTrips:
    """Replay trips in order, including those older than the retained adventure list."""

    def __init__(self) -> None:
        self.starts: dict[str, WorldEventRecord] = {}
        self.pickups: dict[str, WorldEventRecord] = {}
        self.returns: set[str] = set()

    def observe(self, world: World, archive: Archive, event: WorldEventRecord, *, characters: bool) -> bool:
        """Return true for an edition that can be cited from this event onwards."""
        params = event.render_params
        if event.kind == "journey" and "manuscript" in params and "copy_request" not in params:
            verify_copy(world, archive, event, characters=characters)
            return True
        if (event.summary_key not in (DEPARTURE, PICKUP, RETURN) and event.kind != "manuscript_copied"
                and "copy_request" not in params and "manuscript" not in params):
            return False
        trip = self._trip(world, archive, event, characters)
        if event.summary_key == DEPARTURE:
            self._departure(archive, trip, event)
        elif event.summary_key == PICKUP:
            self._pickup(trip, event)
        elif event.summary_key == RETURN:
            self._return(trip, event)
            return True
        else:
            raise ValueError("Unrecognized manuscript event")
        return False

    @staticmethod
    def _trip(world: World, archive: Archive, event: WorldEventRecord, characters: bool) -> str:
        params = event.render_params
        trip = params.get("adventure_id")
        if (not isinstance(trip, str) or not trip or not archive.usage or not archive.usage.definition.regional_annals
                or not event.primary_actor_id or event.secondary_actor_ids or not event.location_id
                or not world.get_location_by_id(event.location_id)
                or (characters and not world.get_character_by_id(event.primary_actor_id))
                or event.visibility != "public" or event.year > world.year or not isinstance(params.get("name"), str)
                or not params["name"].strip() or ("manuscript" in params) != (event.summary_key == RETURN)):
            raise ValueError("Invalid copyist or expedition")
        return trip

    def _departure(self, archive: Archive, trip: str, event: WorldEventRecord) -> None:
        params = event.render_params
        request = params.get("copy_request")
        if (not isinstance(request, dict) or set(request) != {"publication", "source", "library"}
                or any(not isinstance(value, str) or not value for value in request.values())):
            raise ValueError("Missing edition in copy request")
        volume, library = request["publication"], request["library"]
        shelf = archive.shelves.get(library, {}).get(volume)
        if (not shelf or shelf.record_id != request["source"] or shelf.record_id not in event.cause_event_ids
                or volume in archive.shelves.get(event.location_id or "", {}) or event.kind != "adventure_started"
                or trip in self.starts or params.get("player_action") is not True
                or shelf.absolute_day > event.absolute_day or params.get("cause_event_id") != shelf.record_id):
            raise ValueError("This translation was not available for copying")
        self.starts[trip] = event

    def _pickup(self, trip: str, event: WorldEventRecord) -> None:
        start = self.starts.get(trip)
        if (not start or trip in self.pickups or event.kind != "manuscript_copied"
                or start.absolute_day >= event.absolute_day or start.primary_actor_id != event.primary_actor_id):
            raise ValueError("No matching departure for this transcription")
        request = start.render_params["copy_request"]
        if (event.location_id != request["library"] or request["source"] not in event.cause_event_ids
                or event.render_params.get("copy_request") != request):
            raise ValueError("The transcription does not match the requested edition")
        self.pickups[trip] = event

    def _return(self, trip: str, event: WorldEventRecord) -> None:
        pickup = self.pickups.get(trip)
        if (not pickup or trip in self.returns or event.kind != "adventure_study_returned"
                or event.location_id != self.starts[trip].location_id
                or event.primary_actor_id != pickup.primary_actor_id
                or pickup.absolute_day >= event.absolute_day or pickup.record_id not in event.cause_event_ids
                or "copy_request" in event.render_params):
            raise ValueError("The manuscript never returned from the library")
        if any(event.render_params.get(k) != v for k, v in _manifest(pickup, event.location_id or "").items()):
            raise ValueError("Different manuscript returned")
        self.returns.add(trip)

    def verify_runs(self, world: World) -> None:
        for run in (*world.active_adventures, *world.completed_adventures):
            trip, goal = run.adventure_id, run.objective
            start = self.starts.get(trip)
            if not start and not (goal and goal.study_volume):
                continue
            if not start or not goal or not goal.study_volume or not run.itinerary or run.origin == run.destination:
                raise ValueError("Missing expedition for a manuscript")
            request = dict(publication=goal.study_volume, source=goal.evidence_event_id, library=run.destination)
            if (start.render_params["copy_request"] != request
                    or start.primary_actor_id != run.character_id or start.location_id != run.origin
                    or start.year != run.year_started or run.member_ids != [run.character_id]
                    or (goal.status == "completed") != (trip in self.pickups)
                    or (run.outcome == "safe_return" and goal.status == "completed") != (trip in self.returns)):
                raise ValueError("The expedition does not match the copyist's record")
