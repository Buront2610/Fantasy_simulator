"""Which parts of a foreign call for help can be understood at the departure site?"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from ..adventure.road_search import search_days
from ..character_model.life_stages import life_stages
from ..world_language.inscriptions import WORD_SCORE
from ..world_location.names import inscribed_name

if TYPE_CHECKING:
    from ..character import Character
    from ..simulation import Simulator
    from ..world import World
    from .relief import RescuePlan


@dataclass(frozen=True)
class Sign:
    site_id: str
    spelling: str
    name: str
    current: str | None


@dataclass(frozen=True)
class Reading:
    leader_id: str
    reader_id: str
    negative: str
    waiting: str


@dataclass(frozen=True)
class DistressMessage:
    language: str
    clauses: tuple[str, ...]
    signs: tuple[Sign, ...]
    readings: tuple[Reading, ...]
    days: int

    def to_dict(self) -> dict[str, Any]:
        return dict(language=self.language, clauses=list(self.clauses), days=self.days,
                    signs=[asdict(s) for s in self.signs], readings=[asdict(r) for r in self.readings])


def _understand_each_other(leader: Character, reader: Character) -> bool:
    return any(min(score, reader.known_languages.get(lang, 0)) >= WORD_SCORE
               for lang, score in leader.known_languages.items())


def _reader(world: World, leader: Character, language: str) -> Character | None:
    if leader.known_languages.get(language, 0) >= WORD_SCORE:
        return leader
    # A bilingual resident can point out the sign before departure without joining the expedition.
    for actor in world.characters:
        if (actor.alive and actor.injury_status == "none" and not actor.active_adventure_id
                and not actor.care_adventure_id and actor.known_languages.get(language, 0) >= WORD_SCORE
                and world.character_presence_location_id(actor) == leader.location_id
                and life_stages(actor, world).mature(actor.age) and _understand_each_other(leader, actor)):
            return actor
    return None


def _sign(world: World, note: dict[str, Any], site: str) -> Sign:
    label = note["signs"][site]
    current = inscribed_name(world, site)
    old = note.get("endonyms", {}).get(site)
    changed = old and old != current and label == world.location_name(site)
    return Sign(site, note["spellings"][site], label, current if changed else None)


def read_message(sim: Simulator, report_id: str, plans: list[RescuePlan]) -> DistressMessage | None:
    """Expose no answer in the offer unless a specific person can interpret the text."""
    world = sim.world
    event = world.get_event_by_id(report_id)
    if not event or not plans or not (note := event.render_params.get("distress")):
        return None
    days = search_days(sim._adventure_interval())
    if not days:
        return None
    signs = tuple(_sign(world, note, site) for site in sorted(note["signs"]))
    readings = []
    for plan in plans:
        leader = world.get_character_by_id(plan.leader_id)
        if leader and (reader := _reader(world, leader, note["language"])):
            readings.append(Reading(leader.char_id, reader.char_id, note["negative"], note["waiting"]))
    return DistressMessage(note["language"], tuple(note["clauses"]), signs, tuple(readings), days)
