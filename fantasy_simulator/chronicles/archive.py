"""A disposable index of the chronicle. The history owns every original and every reading."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterator

from ..world_event.injury import death_subject

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from ..world_event.models import WorldEventRecord
    from .model import Tablet
    from .word_routes import Usage

BURIAL_YEARS = 150
FIELD_KINDS = {"tablet_excavated", "tablet_studied"}


@dataclass(frozen=True)
class Key:
    source_id: str
    site_id: str


@dataclass(frozen=True)
class Original:
    event: WorldEventRecord
    tablet: Tablet

    @property
    def key(self) -> Key:
        return Key(self.event.record_id, self.tablet.site_id)

    def buried_long_enough(self, year: int) -> bool:
        return year - self.event.year >= BURIAL_YEARS


def citation(record: WorldEventRecord) -> Key:
    receipt = record.render_params["chronicle"]
    return Key(receipt["source_id"], receipt["site_id"])


class Archive:
    """Replay in insertion order. A forgotten or not-yet-found text cannot teach a reader."""

    def __init__(self, usage: Usage | None = None) -> None:
        self.usage = usage
        self.desk_site = ""
        self.originals: dict[Key, Original] = {}
        self.finds: dict[Key, WorldEventRecord] = {}
        self.notes: dict[Key, list[WorldEventRecord]] = {}
        self.published: dict[Key, WorldEventRecord] = {}
        self.reserved: set[Key] = set()
        self.words: dict[tuple[str, str, str], str] = {}
        self.patterns: dict[tuple[str, str], str] = {}
        self.quotations: dict[tuple[str, str, int], Key] = {}
        self.studies: dict[str, WorldEventRecord] = {}
        self.deceased: set[str] = set()
        self.recited: dict[tuple[str, str], set[str]] = {}
        self.shelves: dict[str, dict[str, WorldEventRecord]] = {}
        self.copies: dict[str, WorldEventRecord] = {}
        self.deliveries: dict[str, str] = {}

    @classmethod
    def current(cls, world: World) -> Archive:
        from .word_routes import Usage

        archive = cls(Usage(world._setting_bundle.world_definition, world.language_evolution_history))
        for event in world.event_records:
            archive.add(event)
        for run in world.active_adventures:
            goal = run.objective
            if goal and goal.excavation_id:
                archive.reserved.add(Key(goal.excavation_id, run.destination))
        return archive

    def add(self, event: WorldEventRecord) -> None:
        if who := death_subject(event):
            self.deceased.add(who)
        if event.kind == "tablet_recited" and event.primary_actor_id:
            recital = event.render_params["recital"]
            self.recited.setdefault((event.primary_actor_id, recital["language"]), set()).add(recital["verb"])
        if self.usage:
            self.usage.observe(event)
        for tablet in event.tablets:
            original = Original(event, tablet)
            self.originals[original.key] = original
        if "manuscript" in event.render_params and event.location_id:
            volume = event.render_params["manuscript"]["publication"]
            # A traveller might have beaten the returning copyist home.
            self.shelves.setdefault(event.location_id, {}).setdefault(volume, event)
            self.copies[event.record_id] = event
        receipt = event.render_params.get("chronicle")
        if receipt is None:
            return
        key = citation(event)
        if receipt["action"] == "dig":
            self.finds[key] = event
            self.notes[key] = []
            return
        self.notes[key].append(event)
        self.studies[event.record_id] = event
        if receipt["published"] and event.location_id:
            self.shelves.setdefault(event.location_id, {})[event.record_id] = event
        self._learn(key, event)

    def _learn(self, key: Key, event: WorldEventRecord) -> None:
        receipt = event.render_params["chronicle"]
        language = self.originals[key].tablet.language_key
        for root, form in receipt["words"].items():
            self.words.setdefault((language, root, form), event.record_id)
        if receipt["published"]:
            self.published[key] = event
            self.patterns.setdefault((language, receipt["pattern"]), event.record_id)
            original = self.originals[key]
            if original.tablet.frame_key == "annals_arrival_quote":
                data = original.event.render_params["arrival_speech"]
                self.quotations.setdefault((data["donor"], data["form"], data["entry"]), key)

    def at_desk(self, key: Key, site: str, reader: str, *, commissioned: bool) -> Archive:
        """Project members share their rubbing. Translations travel separately.

        The player's own commissions form a joint collection. A reader can
        remember personal work, but can't cite another team's unfinished notes.
        Rebuild the first usable attestation in historical order.
        """
        desk = Archive(self.usage)
        desk.desk_site = site
        desk.deceased = self.deceased
        desk.originals, desk.finds, desk.notes = self.originals, self.finds, self.notes
        local = self.shelves.get(site, {})
        for study_id, note in self.studies.items():
            other = citation(note)
            own = reader == note.primary_actor_id or key == other
            joint = commissioned and self.published.get(other)
            if own or (joint and joint.kind == "tablet_studied" and note.kind == "tablet_studied"):
                desk._learn(other, note)
            elif copy := local.get(study_id):
                desk._learn(other, note)
                if copy.record_id != study_id:
                    desk.deliveries[study_id] = copy.record_id
        return desk

    def local_speech(self, grammar: LanguageGrammar, cursor: int) -> dict[str, LanguageGrammar]:
        if not self.desk_site or not self.usage:
            return {}
        return self.usage.speech(grammar, self.desk_site, cursor)

    def lesson_sources(self, volume: str, site: str, teacher: str) -> tuple[str, ...]:
        """A public lesson can cite the teacher's work, a commission, or a local edition."""
        note = self.studies.get(volume)
        if not note or self.published.get(citation(note)) is not note:
            return ()
        if (not self.usage or not self.usage.definition.regional_annals
                or note.primary_actor_id == teacher or note.kind == "tablet_studied"):
            return (volume,)
        local = self.shelves.get(site, {}).get(volume)
        if not local:
            return ()
        return (volume,) if local is note else (volume, local.record_id)

    def cited_deliveries(self, citations: list[str]) -> dict[str, str] | None:
        return {note: self.deliveries[note] for note in citations if note in self.deliveries} or None

    def itinerary(self, delivery: str) -> list[WorldEventRecord]:
        path = []
        while delivery in self.copies:
            event = self.copies[delivery]
            path.append(event)
            delivery = event.render_params["manuscript"]["source"]
        return path[::-1]

    def buried(self, year: int, site: str | None = None) -> Iterator[Original]:
        for key, original in self.originals.items():
            if (site is None or key.site_id == site) and key not in self.finds and key not in self.reserved:
                if original.buried_long_enough(year):
                    yield original

    def trench_numbers(self) -> dict[Key, int]:
        """Numbers in each year and settlement stay put even when earlier deposits are excavated."""
        counts: Counter[tuple[str, int]] = Counter()
        numbers = {}
        for key, item in self.originals.items():
            group = key.site_id, item.event.year
            counts[group] += 1
            numbers[key] = counts[group]
        return numbers

    def unread(self) -> Iterator[Key]:
        return (key for key in self.finds if key not in self.published)

    def rejected(self, key: Key) -> set[str]:
        return {note.render_params["chronicle"]["guess"] for note in self.notes[key]
                if note.render_params["chronicle"]["method"] == "reject"}
