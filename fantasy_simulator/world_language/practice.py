"""Annual conversations in living regional varieties, based on one pre-aging census."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..character_model.life_stages import available_for_event, life_stages
from ..i18n import tr
from .regional import DIALECT

if TYPE_CHECKING:
    from ..character import Character
    from ..language.state import LanguageEvolutionRecord
    from ..world import World
    from ..world_event.models import EventResult, WorldEventRecord

SPEAKER, FLUENT = 35, 75
PRACTICE_GAIN = 5
_CLOSE = {"family", "parent", "child", "spouse", "friend", "mentor", "disciple"}
_MILESTONES = {SPEAKER: "events.aging_conversation.summary", FLUENT: "events.aging_fluency.summary"}


@dataclass(frozen=True)
class Conversation:
    dialect: LanguageEvolutionRecord
    partner: Character
    before: int

    @property
    def after(self) -> int:
        return min(90, self.before + PRACTICE_GAIN)

    def annotate(self, learner: Character, result: EventResult) -> None:
        """Only the two thresholds that change reading ability go into the permanent ledger."""
        for threshold, summary in _MILESTONES.items():
            if self.before < threshold <= self.after:
                params = result.metadata["render_params"]
                params.update(dialect=self.dialect.payload["display_name"], partner=self.partner.name,
                              practice={"language": self.dialect.language_key, "partner_id": self.partner.char_id,
                                        "before": self.before, "after": self.after})
                result.metadata.update(summary_key=summary, cause_event_id=self.dialect.cause_event_id)
                result.affected_characters.append(self.partner.char_id)
                result.description = tr(summary, **params)
                learner.add_history(result.description)
                break


def _can_start(learner: Character, partner: Character, local: bool, level: int) -> bool:
    if level >= SPEAKER:
        return True
    if not local and not level and _CLOSE.isdisjoint(learner.get_relation_tags(partner.char_id)):
        return False
    return any(score >= SPEAKER and partner.known_languages.get(key, 0) >= SPEAKER
               for key, score in learner.known_languages.items())


def _choose(
    learner: Character, neighbors: list[Character], site: str,
    dialects: list[tuple[LanguageEvolutionRecord, str]],
) -> Conversation | None:
    options = {}
    for change, origin in dialects:
        key = change.language_key
        level = learner.known_languages.get(key, 0)
        if level >= 90:
            continue
        for partner in neighbors:
            ability = partner.known_languages.get(key, 0)
            if partner is learner or ability < SPEAKER:
                continue
            if _can_start(learner, partner, origin == site, level):
                rank = (origin != site, -level, -ability, key, partner.char_id)
                options[rank] = Conversation(change, partner, level)
    return options[min(options)] if options else None


def practice_dialects(world: World) -> dict[str, Conversation]:
    """At most one variety per adult. Newly competent partners join the next annual census."""
    dialects = []
    for change in world.language_evolution_history:
        if change.cause_key == DIALECT:
            event = world.get_event_by_id(change.cause_event_id)
            if not event or not event.location_id:
                raise ValueError("Missing dialect origin")
            dialects.append((change, event.location_id))
    if not dialects:
        return {}
    groups: dict[str, list[Character]] = defaultdict(list)
    for actor in world.characters:
        if (available_for_event(actor) and not actor.care_adventure_id and actor.injury_status != "serious"
                and life_stages(actor, world).mature(actor.age)):
            if site := world.character_presence_location_id(actor):
                groups[site].append(actor)
    choices = {a.char_id: choice for site, group in groups.items() if len(group) > 1 for a in group
               if (choice := _choose(a, group, site, dialects))}
    for actor in world.characters:
        if session := choices.get(actor.char_id):
            actor.known_languages[session.dialect.language_key] = session.after
    return choices


def _origin(record: WorldEventRecord, prior: dict[str, WorldEventRecord]) -> dict:
    if len(record.cause_event_ids) != 1:
        raise ValueError("Missing conversation origin")
    source = prior.get(record.cause_event_ids[0])
    if (not source or source.year > record.year or source.kind != "migrant_speech"
            or not isinstance(source.render_params.get("arrival_speech"), dict)):
        raise ValueError("Invalid conversation origin")
    dialect = source.render_params["arrival_speech"].get("dialect")
    if not isinstance(dialect, dict):
        raise ValueError("Missing dialect at conversation origin")
    return dialect


def _milestone(record: WorldEventRecord, prior: dict[str, WorldEventRecord]) -> tuple[str, str, int]:
    params = record.render_params
    data = params.get("practice")
    if record.kind != "aging" or not record.location_id or not record.primary_actor_id or not isinstance(data, dict):
        raise ValueError("Invalid conversation record")
    dialect = _origin(record, prior)
    partner = data.get("partner_id")
    if (data.get("language") != dialect.get("key")
            or params.get("dialect") != dialect.get("name") or not isinstance(partner, str) or not partner
            or record.secondary_actor_ids != [partner] or partner == record.primary_actor_id):
        raise ValueError("Invalid conversation partners or language")
    before, after = data.get("before"), data.get("after")
    if type(before) is int and type(after) is int and after == before + PRACTICE_GAIN:
        for threshold, summary in _MILESTONES.items():
            if before < threshold <= after and record.summary_key == summary:
                return record.primary_actor_id, data["language"], threshold
    raise ValueError("Invalid conversation threshold")


def validate_conversations(world: World, *, characters: bool) -> None:
    origins: dict[str, WorldEventRecord] = {}
    seen = set()
    for event in world.event_records:
        if "practice" in event.render_params or event.summary_key in _MILESTONES.values():
            mark = _milestone(event, origins)
            if mark in seen:
                raise ValueError("Duplicate conversation milestone")
            pair = (mark[0], event.secondary_actor_ids[0])
            if characters and any(not world.get_character_by_id(cid) for cid in pair):
                raise ValueError("Missing conversation partner")
            seen.add(mark)
        if event.kind == "migrant_speech":
            origins[event.record_id] = event
