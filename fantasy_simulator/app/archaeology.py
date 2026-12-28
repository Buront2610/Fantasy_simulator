"""Player fieldwork. A local action spends a day. A distant one sends a real expedition."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable, Iterator

from ..adventure import AdventureRun, exploration_run, generate_adventure_id
from ..adventure.objective import AdventureObjective
from ..adventure.routing import capture_travel_network, shortest_itinerary
from ..chronicles.archive import Archive, Key
from ..chronicles.decipher import Reading
from ..chronicles.fieldwork import dig_params, prepare, sources, study_note, summary_key
from ..chronicles.grammar import scribal_grammar
from ..i18n import tr
from ..simulation.adventure_transaction import restore_start_rng_on_failure
from ..simulation.adventure_travel import TransportEstimate, estimate_transport
from ..simulation.study_day import study_day
from .archive_visits import available_readers
from .exploration import exploration_leaders

if TYPE_CHECKING:
    from ..character import Character
    from ..simulation.engine import Simulator
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class Excavation:
    key: Key
    year: int
    reader_id: str
    origin: str
    travel: TransportEstimate | None
    number: int


def _reader(sim: Simulator, reader_id: str) -> tuple[Character, str]:
    if not sim.get_pending_adventure_choices():
        for actor, location in available_readers(sim):
            if actor.char_id == reader_id:
                return actor, location
    raise ValueError("Unavailable reader or pending decision")


def _offers(
    sim: Simulator, readers: Iterable[tuple[Character, str]], key: Key | None = None,
) -> Iterator[tuple[Character, Excavation]]:
    """Quote a single screen of offers against one snapshot of the map and deposits."""
    world = sim.world
    archive = Archive.current(world)
    deposits = [o for o in archive.buried(world.year, key.site_id if key else None)
                if key is None or o.key == key]
    if not deposits:
        return
    numbers = archive.trench_numbers()
    leaders = {actor.char_id for actor in exploration_leaders(sim)}
    network = capture_travel_network(world) if leaders else {}
    for actor, origin in readers:
        travel: dict[str, TransportEstimate | None] = {origin: None}
        for original in deposits:
            site = original.tablet.site_id
            if site not in travel:
                if (actor.char_id not in leaders or not shortest_itinerary(network, origin, site)
                        or not shortest_itinerary(network, site, origin)):
                    continue
                travel[site] = estimate_transport(world, actor, site, sim._adventure_interval(),
                                                  purpose="explore", network=network)
            yield actor, Excavation(original.key, original.event.year, actor.char_id, origin, travel[site],
                                    numbers[original.key])


def excavation_options(sim: Simulator, reader_id: str) -> list[Excavation]:
    """One sealed slot per deposit. Do not reveal its language, people or story in the offer."""
    offers = (plan for _, plan in _offers(sim, [_reader(sim, reader_id)]))
    return sorted(offers, key=lambda p: (p.travel.completion_day if p.travel else 0, p.key.site_id, p.year))


def candidates_for_dig(sim: Simulator, key: Key) -> list[tuple[Character, Excavation]]:
    if sim.get_pending_adventure_choices():
        return []
    return list(_offers(sim, available_readers(sim), key))


def candidates_for_study(sim: Simulator, key: Key) -> list[tuple[Character, str, Reading]]:
    if sim.get_pending_adventure_choices():
        return []
    world = sim.world
    archive = Archive.current(world)
    grammar = scribal_grammar(world)
    return [(actor, site, prepare(world, archive, key, actor, grammar=grammar)[0])
            for actor, site in available_readers(sim)]


def _spend_day(
    sim: Simulator, actor: Character, site: str, params: dict[str, Any], causes: list[str],
) -> WorldEventRecord:
    key = summary_key(params["chronicle"])
    kind = "tablet_excavated" if params["chronicle"]["action"] == "dig" else "tablet_studied"
    params["player_action"] = True
    with study_day(sim):
        return sim._record_world_event(
            tr(key, **params), kind=kind, location_id=site, primary_actor_id=actor.char_id,
            summary_key=key, render_params=params, cause_event_ids=causes,
        )


@restore_start_rng_on_failure
def excavate(sim: Simulator, plan: Excavation) -> WorldEventRecord | AdventureRun:
    if not isinstance(plan, Excavation) or plan not in excavation_options(sim, plan.reader_id):
        raise ValueError("Unavailable excavation")
    actor, origin = _reader(sim, plan.reader_id)
    if origin == plan.key.site_id:
        original = Archive.current(sim.world).originals[plan.key]
        return _spend_day(sim, actor, origin, dig_params(original, actor.name, actor.culture_key), [])
    site = sim.world.get_location_by_id(plan.key.site_id)
    if not site:
        raise ValueError("Unknown excavation site")
    run = exploration_run(actor, sim.world, site, adventure_id=generate_adventure_id(sim.id_rng))
    run.objective = AdventureObjective(excavation_id=plan.key.source_id)
    sim._commit_adventure_start(run, [actor], requested=True)
    return run


def preview(sim: Simulator, key: Key, reader_id: str) -> Reading:
    actor, _ = _reader(sim, reader_id)
    return prepare(sim.world, Archive.current(sim.world), key, actor)[0]


def study(sim: Simulator, key: Key, reader_id: str, guess: str | None = None) -> WorldEventRecord:
    """Study a public rubbing; the reader stays where they are and the original stays at its find spot."""
    actor, site = _reader(sim, reader_id)
    archive = Archive.current(sim.world)
    reading, skills, cursor = prepare(sim.world, archive, key, actor)
    note = study_note(archive, key, reading, skills, cursor, actor.culture_key, guess)
    params = {"name": actor.name, "layer": archive.originals[key].event.year, "chronicle": note}
    return _spend_day(sim, actor, site, params, sources(archive, key, note))
