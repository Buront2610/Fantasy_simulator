"""Recover a little of a half-remembered dialect by reading an attested verb aloud."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..world_language.practice import PRACTICE_GAIN, SPEAKER
from ..world_language.regional import DIALECT
from .archive import Archive, Key, citation
from .grammar import FRAMES

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord

RECITAL = "tablet_recited"
SUMMARY = "chronicle.recital_event"


@dataclass(frozen=True)
class Recital:
    source: Key
    learner: str
    site: str
    language: str
    dialect: str
    verb: str
    form: str
    before: int
    sources: tuple[str, ...]

    @property
    def after(self) -> int:
        return min(SPEAKER, self.before + PRACTICE_GAIN)

    def receipt(self) -> dict[str, str | int]:
        return dict(publication=self.sources[0], language=self.language, verb=self.verb, form=self.form,
                    before=self.before, after=self.after)


def propose(archive: Archive, key: Key, learner: str, site: str, before: int) -> Recital | None:
    usage = archive.usage
    note = archive.published.get(key)
    if (not usage or not usage.definition.regional_annals or not note or learner in archive.deceased
            or type(before) is not int or not 0 < before < SPEAKER):
        return None
    sources = archive.lesson_sources(note.record_id, site, learner)
    tablet = archive.originals[key].tablet
    language = tablet.language_key
    verb = FRAMES[tablet.frame_key].predicate
    if not sources or verb in archive.recited.get((learner, language), ()):
        return None
    # The old form can differ from the modern verb. It must occur on this published page.
    form = note.render_params["chronicle"]["words"].get(verb)
    if not form:
        return None
    for change in usage.history[:tablet.cursor]:
        if change.cause_key == DIALECT and change.kind == "split" and change.language_key == language:
            return Recital(key, learner, site, language, change.payload["display_name"], verb, form, before, sources)
    return None


def _from_edition(archive: Archive, event: WorldEventRecord) -> Recital:
    params = event.render_params
    data = params.get("recital")
    actor, site = event.primary_actor_id, event.location_id
    if (event.kind != RECITAL or event.summary_key != SUMMARY or not actor or not site
            or not isinstance(data, dict) or not isinstance(data.get("publication"), str)
            or type(data.get("after")) is not int or len(event.tablets) != 1):
        raise ValueError("Invalid recital")
    note = archive.studies.get(data["publication"])
    if not note or (note.year, note.month, note.day) > (event.year, event.month, event.day):
        raise ValueError("Missing or future recital source")
    plan = propose(archive, citation(note), actor, site, data.get("before", 0))
    if not plan or data != plan.receipt() or tuple(event.cause_event_ids) != plan.sources:
        raise ValueError("Recital does not match the published verb or local copy")
    return plan


def check_recital(world: World, archive: Archive, event: WorldEventRecord, *, characters: bool) -> None:
    plan = _from_edition(archive, event)
    params = event.render_params
    tablet = event.tablets[0]
    if (params.get("dialect") != plan.dialect or tablet.site_id != plan.site
            or tablet.frame_key != "annals_recital"
            or dict(tablet.names) != {"person": params.get("name"), "form": f"‹{plan.form}›"}):
        raise ValueError("Recital tablet does not match the reader or dialect")
    if characters:
        learner = world.get_character_by_id(plan.learner)
        if not learner or learner.known_languages.get(plan.language, 0) < plan.after:
            raise ValueError("Missing learner or lost recital progress")


def voices(world: World, publication: str, language: str) -> list[WorldEventRecord]:
    """Readers of this edition, then attested milestones with these speakers in chronological order."""
    readers: set[str] = set()
    speakers: set[str] = set()
    chain = []
    for record in world.event_records:
        actor = record.primary_actor_id
        if not actor:
            continue
        recital = record.render_params.get("recital")
        if recital and recital["publication"] == publication and recital["language"] == language:
            readers.add(actor)
            if recital["after"] >= SPEAKER:
                speakers.add(actor)
            chain.append(record)
        practice = record.render_params.get("practice")
        if not practice or practice["language"] != language:
            continue
        if actor in readers or practice["partner_id"] in speakers and practice["before"] < SPEAKER:
            speakers.add(actor)
            chain.append(record)
    return chain
