"""Send a named scholar to fetch a published translation for a particular town."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..adventure.objective import AdventureObjective
from ..adventure.routing import capture_travel_network
from ..chronicles.archive import Archive, Key
from ..chronicles.fieldwork import prepare
from ..chronicles.grammar import scribal_grammar
from .archive_visits import available_readers, start_study_trip, travel_to_archive

if TYPE_CHECKING:
    from ..adventure import AdventureRun
    from ..simulation.adventure_travel import TransportEstimate
    from ..simulation.engine import Simulator


@dataclass(frozen=True)
class CopyTrip:
    text: Key
    publication: str
    edition: str
    reader: str
    travel: TransportEstimate
    day: int

    @property
    def home(self) -> str:
        return self.travel.route[0]

    @property
    def library(self) -> str:
        return self.travel.route[-1]


@dataclass(frozen=True)
class Prospect:
    """Compare only excavated rubbings. No hidden text, people or answers."""

    text: Key
    reader: str
    words: int
    method: str


def copy_trips(sim: Simulator, text: Key, archive: Archive | None = None) -> list[CopyTrip]:
    """Offer the quickest reachable shelf to each available reader."""
    if not sim.world._setting_bundle.world_definition.regional_annals or sim.get_pending_adventure_choices():
        return []
    archive = archive or Archive.current(sim.world)
    publication = archive.published.get(text)
    if not publication:
        return []
    volume = publication.record_id
    served = {site: shelf[volume] for site, shelf in archive.shelves.items() if volume in shelf}
    ordered = {run.origin for run in sim.world.active_adventures
               if run.objective and run.objective.study_volume == volume}
    network = capture_travel_network(sim.world)
    options = []
    for reader, home in available_readers(sim):
        if home in served or home in ordered:
            continue
        estimates = [path for site in served if (path := travel_to_archive(sim, reader, home, site, network))]
        if estimates:
            travel = min(estimates, key=lambda path: (path.completion_day, path.route))
            source = served[travel.route[-1]]
            options.append(CopyTrip(text, volume, source.record_id, reader.char_id, travel, sim.elapsed_days))
    return sorted(options, key=lambda plan: (plan.travel.completion_day, plan.home, plan.reader))


def prospects(sim: Simulator, archive: Archive, trip: CopyTrip) -> list[Prospect]:
    """What could this copy change at home, given today's evidence and readers?"""
    world = sim.world
    grammar = scribal_grammar(world)
    results = []
    projected = copy(archive)
    shelf = {**archive.shelves.get(trip.home, {}), trip.publication: archive.published[trip.text]}
    projected.shelves = {**archive.shelves, trip.home: shelf}
    for reader, home in available_readers(sim):
        if home != trip.home:
            continue
        for key in archive.finds.keys() - archive.published.keys():
            after = prepare(world, projected, key, reader, grammar=grammar)[0]
            if trip.publication not in after.citations:
                continue
            before = prepare(world, archive, key, reader, grammar=grammar)[0]
            gained = len(after.known) - len(before.known)
            if gained > 0 or before.method != after.method:
                results.append(Prospect(key, reader.char_id, max(0, gained), after.method))
    return sorted(results, key=lambda p: (p.method != "parallel", -p.words, p.text.site_id, p.text.source_id, p.reader))


def fetch_translation(sim: Simulator, plan: CopyTrip) -> AdventureRun:
    if not isinstance(plan, CopyTrip) or plan not in copy_trips(sim, plan.text):
        raise ValueError("Unavailable translation, reader, or route")
    goal = AdventureObjective(purpose="study", evidence_event_id=plan.edition, study_volume=plan.publication)
    return start_study_trip(sim, plan.reader, plan.home, plan.library, goal)
