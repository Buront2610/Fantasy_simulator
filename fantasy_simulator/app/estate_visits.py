"""Find a documented original and send a reader who could preserve at least one word."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..adventure.estate import estate_reference
from ..adventure.objective import AdventureObjective
from ..adventure.routing import capture_travel_network
from ..i18n import tr
from ..simulation.study_day import study_day
from ..world_event.injury import death_subject
from ..world_language.estates import estate_page
from ..world_language.inscriptions import ReadingSession
from .archive_visits import available_readers, start_study_trip, travel_to_archive

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..simulation.adventure_travel import TransportEstimate
    from ..simulation.engine import Simulator
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class EstateVisit:
    artifact_id: str
    keeper_id: str
    estate_event_id: str
    custody_operation: str
    reader_id: str
    origin: str
    destination: str
    words_recognized: int
    proficiency: int
    travel: TransportEstimate | None

    def to_dict(self) -> dict[str, Any]:
        return {**vars(self), "travel": self.travel.to_dict() if self.travel else None}


def _originals(sim: Simulator) -> list[tuple[dict[str, str], str]]:
    world = sim.world
    departed = {run.objective.study_estate for run in world.active_adventures if run.objective}
    keepers = {a.char_id for a in world.characters if not a.alive}
    deaths = {victim: event for event in world.event_records
              if (victim := death_subject(event)) in keepers and event.absolute_day <= sim.elapsed_days}
    originals = []
    for item in world.assets.artifacts.values():
        if (item.kind != "lore_fragment" or not item.inscription_stage or item.custodian.kind != "character"
                or not item.history or item.history[-1] in departed):
            continue
        death = deaths.get(item.custodian.reference_id)
        receipt = world.assets.operations[item.history[-1]]
        if (not death or not receipt.get("event_id") or receipt["tick"] > death.absolute_day
                or receipt["kind"] != "artifact_move"):
            continue
        if death.location_id:
            originals.append((estate_reference(world.assets, death, item.history[-1]), death.location_id))
    return originals


def estate_visits(sim: Simulator) -> list[EstateVisit]:
    if sim.get_pending_adventure_choices() or not (originals := _originals(sim)):
        return []
    world = sim.world
    network = capture_travel_network(world)
    readings = ReadingSession(world)
    copied = {(n.primary_actor_id, n.render_params["custody_operation"])
              for n in readings.notes if "estate_event_id" in n.render_params}
    visits = []
    for actor, origin in available_readers(sim):
        routes: dict[str, TransportEstimate | None] = {origin: None}
        for proof, site in originals:
            if (actor.char_id, proof["custody_operation"]) in copied:
                continue
            reading = readings.read(world.assets.artifacts[proof["artifact_id"]], actor)
            if not reading or not reading.words:
                continue
            if site not in routes:
                routes[site] = travel_to_archive(sim, actor, origin, site, network)
            if site == origin or routes[site]:
                visits.append(EstateVisit(
                    proof["artifact_id"], proof["keeper_id"], proof["estate_event_id"],
                    proof["custody_operation"], actor.char_id, origin, site,
                    len(reading.words), reading.proficiency, routes[site],
                ))
    return sorted(visits, key=lambda v: (v.travel.outbound if v.travel else 0, -v.proficiency,
                                         v.artifact_id, v.reader_id))


def copy_estate(sim: Simulator, visit: EstateVisit) -> AdventureRun | WorldEventRecord:
    if visit not in estate_visits(sim):
        raise ValueError("This estate or reader is no longer available")
    if visit.travel:
        goal = AdventureObjective(purpose="study", evidence_event_id=visit.estate_event_id,
                                  study_estate=visit.custody_operation)
        return start_study_trip(sim, visit.reader_id, visit.origin, visit.destination, goal)
    world = sim.world
    death = world.get_event_by_id(visit.estate_event_id)
    reference = estate_reference(world.assets, death, visit.custody_operation)
    page = estate_page(world, reference, visit.reader_id)
    if not page:
        raise ValueError("No legible original here")
    params, causes = page
    key = "events.estate_recorded.summary"
    with study_day(sim):
        note = sim._record_world_event(
            tr(key, **params), kind="inscription_studied", location_id=visit.destination,
            primary_actor_id=visit.reader_id, cause_event_ids=list(causes), summary_key=key,
            render_params=dict(params, player_action=True),
        )
    return note
