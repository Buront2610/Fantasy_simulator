"""A word reaches another town with a speaker, after the two accounts of that trip.

The language history dates introductions. A journey names the immediate
witness at its origin, so that we can replay dissemination without consulting
present-day residents, the current road closures, or the language of the UI.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, Sequence

from ..language.innovation_rules import MIGRATION_CONTACT
from ..language.loan_history import TEACHING
from ..world_language.regional import language_at
from .caravans import check_carrier

if TYPE_CHECKING:
    from ..content.setting_bundle_schema import WorldDefinition
    from ..language.grammar import LanguageGrammar
    from ..language.state import LanguageEvolutionRecord
    from ..world import World
    from ..world_event.models import WorldEventRecord

REGIONAL_WORDS = {"route_reopened": "salt", MIGRATION_CONTACT: "traveller"}
Limits = tuple[tuple[str, int], ...]


class Usage:
    """An index rebuilt from settlement and travel evidence, never a second saved history."""

    def __init__(self, definition: WorldDefinition, history: Sequence[LanguageEvolutionRecord]) -> None:
        self.definition = definition
        self.history = history
        self.origins = {
            change.cause_event_id: index for index, change in enumerate(history, 1)
            if definition.regional_annals and change.kind == "borrowing" and change.cause_event_id
            and ((change.cause_key in REGIONAL_WORDS
                  and change.payload.get("root_key") == REGIONAL_WORDS[change.cause_key])
                 or (change.cause_key == TEACHING and "taught_at" in change.payload))
        }
        self.sites: dict[int, dict[str, WorldEventRecord]] = {index: {} for index in self.origins.values()}
        self.words = {(history[n - 1].language_key, history[n - 1].payload["root_key"]) for n in self.sites}
        self.roots = {root for _, root in self.words}

    @classmethod
    def current(cls, world: World) -> Usage:
        index = cls(world._setting_bundle.world_definition, world.language_evolution_history)
        if index.origins:
            for record_id in index.origins:
                if event := world.get_event_by_id(record_id):
                    index.observe(event)
            for journey in world.get_events_by_kind("journey"):
                if "word_passage" in journey.render_params:
                    index.observe(journey)
        return index

    @classmethod
    def for_tablet(
        cls, world: World, grammar: LanguageGrammar, language: str, site: str, roots: set[str],
    ) -> Limits:
        if roots.isdisjoint(REGIONAL_WORDS.values()) and not any(
            e.render_params.get("lesson", {}).get("root") in roots for e in world.get_events_by_kind(TEACHING)
        ):
            return ()
        return cls.current(world).limits(grammar, language, site, roots)

    def observe(self, event: WorldEventRecord) -> None:
        if index := self.origins.get(event.record_id):
            site = (event.render_params.get("from_location_id") if event.kind == "route_reopened"
                    else event.location_id)
            if not isinstance(site, str) or not site:
                raise ValueError("Missing birthplace of a local word")
            self.sites[index][site] = event
        if "word_passage" in event.render_params:
            data = event.render_params["word_passage"]
            if (not isinstance(data, dict) or not isinstance(data.get("words"), dict)
                    or not data["words"].keys() <= self.origins.keys()):
                raise ValueError("Invalid word passage or unknown origin")
            for loan in data["words"]:
                self.sites[self.origins[loan]][event.location_id or ""] = event

    def limits(
        self, grammar: LanguageGrammar, language: str, site: str, roots: set[str], cursor: int | None = None,
    ) -> Limits:
        pending = roots.intersection(self.roots)
        if not self.origins or not pending:
            return ()
        limits = {}
        for step in reversed(grammar.history.stage(language, cursor=cursor).steps):
            change = step.change
            if not pending:
                break
            if not change or change.kind not in ("lexical", "borrowing"):
                continue
            root = change.payload["root_key"]
            if root not in pending:
                continue
            if step.cursor in self.sites and site not in self.sites[step.cursor]:
                limits[root] = step.cursor - 1
            else:
                pending.remove(root)
        return tuple(sorted(limits.items()))

    def at_site(
        self, grammar: LanguageGrammar, language: str, site: str, cursor: int | None = None,
    ) -> LanguageGrammar:
        return grammar.retaining(self.limits(grammar, language, site, self.roots, cursor))

    def speech(self, grammar: LanguageGrammar, site: str, cursor: int) -> dict[str, LanguageGrammar]:
        """A researcher can consult local speakers. Foreign languages retain their reference forms."""
        language = language_at(self.definition, self.history, site, cursor=cursor)
        if not language:
            return {}
        local = self.at_site(grammar, language, site, cursor)
        return {language: local} if local is not grammar else {}

    def itinerary(self, index: int, site: str) -> list[WorldEventRecord]:
        """The contact and each successive handoff, including after a later replacement."""
        places = self.sites.get(index, {})
        event = places.get(site)
        chain = []
        while event:
            chain.append(event)
            if event.kind != "journey":
                break
            event = places.get(event.render_params["from_location_id"])
            if len(chain) > len(places):
                raise ValueError("Cyclic word passage")
        return list(reversed(chain))

    def _parcel(self, language: str, origin: str, target: str, cursor: int) -> dict[str, str]:
        """For each meaning send only the newest entry at the source, never revert the target."""
        pending = self.roots.copy()
        result = {}
        for index in range(cursor, 0, -1):
            change = self.history[index - 1]
            if change.language_key != language or change.kind not in ("lexical", "borrowing"):
                continue
            root = change.payload["root_key"]
            if root not in pending:
                continue
            if index not in self.sites or target in self.sites[index]:
                pending.remove(root)
            elif witness := self.sites[index].get(origin):
                pending.remove(root)
                result[change.cause_event_id] = witness.record_id
        return result

    def passage(
        self, origin: str, target: str, route: str, cursor: int, fluency: int,
    ) -> dict[str, Any] | None:
        if not self.origins or fluency < 35:
            return None
        language = language_at(self.definition, self.history, origin, cursor=cursor)
        if not language or language != language_at(self.definition, self.history, target, cursor=cursor):
            return None
        words = self._parcel(language, origin, target, cursor)
        if not words:
            return None
        return dict(route=route, language=language, cursor=cursor, fluency=fluency, words=words)

    def check(self, world: World, event: WorldEventRecord, *, characters: bool) -> None:
        data = event.render_params["word_passage"]
        if not isinstance(data, dict):
            raise ValueError("Invalid word passage")
        origin, target = check_carrier(world, event, data.get("route"), characters=characters)
        index, fluency = data.get("cursor"), data.get("fluency")
        if (type(index) is not int or not 0 <= index <= len(self.history)
                or (index and self.history[index - 1].year > event.year)
                or (index < len(self.history) and self.history[index].year < event.year)
                or type(fluency) is not int or not 35 <= fluency <= 100):
            raise ValueError("Invalid speaker or date of word passage")
        expected = self.passage(origin, target, data["route"], index, fluency)
        if not expected or data != expected or not set(expected["words"].values()) <= set(event.cause_event_ids):
            raise ValueError("Word passage lacks a matching source or supplies an obsolete entry")
        for loan in expected["words"]:
            earlier = self.sites[self.origins[loan]][origin]
            if (earlier.year, earlier.month, earlier.day) > (event.year, event.month, event.day):
                raise ValueError("New word travelled before it reached its carrier")


def carry_words(world: World, event: WorldEventRecord, leg: tuple[str, str, str]) -> WorldEventRecord:
    actor = world.get_character_by_id(event.primary_actor_id or "")
    if not actor:
        return event
    definition = world._setting_bundle.world_definition
    history = world.language_evolution_history
    language = language_at(definition, history, leg[0])
    fluency = actor.known_languages.get(language, 0)
    if fluency < 35 or language != language_at(definition, history, leg[1]):
        return event
    data = Usage.current(world).passage(*leg, len(history), fluency)
    if not data:
        return event
    causes = list(dict.fromkeys([*event.cause_event_ids, *data["words"].values()]))
    return replace(event, render_params={**event.render_params, "word_passage": data}, cause_event_ids=causes)
