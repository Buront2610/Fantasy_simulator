"""Follow a named life, a particular war or a road through public dated evidence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..world_event.injury import death_subject
from .accounts import is_publication, rescuers_and_patients
from .archive import Archive, Key, citation
from .attestations import attestations, reader_visits

if TYPE_CHECKING:
    from ..language.grammar import LanguageGrammar
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class Thread:
    event: WorldEventRecord
    reason: str
    copies: tuple[Key, ...]
    forms: tuple[str, str] | None = None
    research: WorldEventRecord | None = None


@dataclass(frozen=True)
class Reference:
    """Two field notes, one cited by the other. Their original tablets can be centuries apart."""

    source: WorldEventRecord
    reader: WorldEventRecord


def references(archive: Archive, key: Key) -> list[Reference]:
    """Trace the first citation in either direction for each pair of published texts."""
    if key not in archive.published:
        raise ValueError("Unpublished tablet")
    # The final translation can cite the reader's own earlier notes. Those may
    # contain the only surviving citation of another scholar's vocabulary.
    notes = {step.record_id: step for page in archive.published for step in archive.notes[page]}
    sources: dict[Key, Reference] = {}
    uses: dict[Key, Reference] = {}
    for reader in notes.values():
        page = citation(reader)
        for record_id in reader.render_params["chronicle"].get("citations", ()):
            source = notes.get(record_id)
            if source is None:
                continue  # A word can be known while its original is still untranslated.
            origin = citation(source)
            if page != origin:
                if page == key:
                    sources.setdefault(origin, Reference(source, reader))
                elif origin == key:
                    uses.setdefault(page, Reference(source, reader))
    return [*sources.values(), *uses.values()]


def _people(event: WorldEventRecord) -> set[str]:
    if (is_publication(event) or "consignment" in event.render_params) and event.primary_actor_id:
        return {event.primary_actor_id}
    if event.kind in {"birth", "marriage", "migrant_speech", "word_taught", "adventure_road_repaired",
                      "adventure_medicine_given", "adventure_medicine_missed", "tablet_recited"}:
        return {person for person in (event.primary_actor_id, *event.secondary_actor_ids) if person}
    if pair := rescuers_and_patients(event):
        return set(pair)
    if who := death_subject(event):
        return {who}
    return set()


def _war(event: WorldEventRecord) -> str | None:
    if event.kind == "war_declared":
        return event.record_id
    if event.kind in {"war_ended", "war_battle"}:
        return event.render_params.get("cause_event_id") or next(iter(event.cause_event_ids), None)
    return None


def _road(event: WorldEventRecord) -> set[str]:
    params = event.render_params
    if event.kind in {"route_blocked", "route_reopened"} or "consignment" in params:
        return {params["from_location_id"], params["to_location_id"]}
    if event.kind == "adventure_road_repaired":
        repair = params["repair"]
        return {repair["destination"], repair["other_end"]}
    return set()


def _reason(anchor: WorldEventRecord, other: WorldEventRecord) -> str | None:
    if anchor.record_id == other.record_id:
        return "same"
    if other.record_id in anchor.render_params.get("word_passage", {}).get("words", {}):
        return "word_source"
    if anchor.record_id in other.render_params.get("word_passage", {}).get("words", {}):
        return "word_carrier"
    if anchor.kind == other.kind == "migrant_speech":
        if (anchor.render_params["arrival_speech"]["earlier"] == other.record_id
                or other.render_params["arrival_speech"]["earlier"] == anchor.record_id):
            return "arrival"
    shared = _people(anchor).intersection(_people(other))
    if shared:
        rescue = rescuers_and_patients(anchor)
        if rescue and rescue[::-1] == rescuers_and_patients(other) and anchor.absolute_day != other.absolute_day:
            return "reversed"
        if other.kind in {"birth", "marriage"}:
            return "family"
        if death_subject(other):
            return "death"
        return "life"
    if _war(anchor) and _war(anchor) == _war(other):
        return "war"
    if _road(anchor) and _road(anchor) == _road(other):
        return "road"
    if anchor.location_id == other.location_id and other.kind in {"location_renamed", "location_faction_changed"}:
        return "place"
    return None


def _source_key(event: WorldEventRecord, publications: dict[str, Key]) -> Key | None:
    if is_publication(event):
        return citation(event)
    if event.kind == "word_taught":
        return publications.get(event.render_params["lesson"]["publication"])
    if event.kind == "tablet_recited":
        return publications.get(event.render_params["recital"]["publication"])
    return None


def _word_links(archive: Archive, key: Key, grammar: LanguageGrammar | None) -> list[Thread]:
    if not grammar or not any(change.cause_key == "word_taught" for change in grammar.history.history):
        return []
    source = archive.originals[key].event
    forward = source.kind == "word_taught"
    links = []
    for other, form in dict(attestations(grammar, archive, key)).items():
        event = archive.originals[other].event
        lesson = source if forward else event
        pair = (lesson.render_params["lesson"]["form"], form) if form else None
        links.append(Thread(event, "later_use" if forward else "earlier_lesson", (other,), pair))
    return links


def _research_links(
    archive: Archive, key: Key, grammar: LanguageGrammar | None,
) -> tuple[list[Thread], set[str]]:
    links = _word_links(archive, key, grammar)
    visited: set[str] = set()
    if grammar:
        for page, visit, note in reader_visits(grammar, archive, key):
            other_key = visit if page == key else page
            reason = "reader_visit" if page == key else "visitor_study"
            links.append(Thread(archive.originals[other_key].event, reason, (other_key,), research=note))
            visited.add(other_key.source_id)
    return links, visited


def follow(archive: Archive, key: Key, grammar: LanguageGrammar | None = None) -> list[Thread]:
    """An entry point requires an earned translation. Public history can point to other deposits.

    Never match display text, contemporary site ownership or a coincidental name.
    A war is keyed to the declaration, so recurring wars stay separate.
    """
    if key not in archive.published:
        raise ValueError("Unpublished tablet")
    source = archive.originals[key].event
    publications = {p.record_id: k for k, p in archive.published.items()}
    cited = _source_key(source, publications)
    links, visited = _research_links(archive, key, grammar)
    for item in archive.originals.values():
        other = item.event
        if other.record_id in visited:
            continue
        visited.add(other.record_id)
        if cited and cited.source_id == other.record_id:
            # Cite precisely the text this interpreter actually read, not every other account of it.
            links.append(Thread(other, "source", (cited,)))
            continue
        relation = {"word_taught": "lesson", "tablet_recited": "recital"}.get(other.kind, "interpreter")
        reason = relation if _source_key(other, publications) == key else _reason(source, other)
        if reason:
            others = tuple(Key(other.record_id, t.site_id) for t in other.tablets)
            copies = tuple(k for k in others if k != key)
            if copies:
                links.append(Thread(other, reason, copies))
    priority = {"same": 0, "source": 1, "reversed": 2, "interpreter": 3, "arrival": 3, "lesson": 3,
                "later_use": 2, "earlier_lesson": 2, "reader_visit": 2, "visitor_study": 2,
                "word_source": 2, "word_carrier": 3, "recital": 2}
    return sorted(links, key=lambda t: (priority.get(t.reason, 4), t.event.year, t.event.month, t.event.day))


def transmission(archive: Archive) -> list[tuple[Key, ...]]:
    """Join the exact tablets that successive researchers read, earliest first.

    A new reading can itself become the subject of an inscription. Unlike a
    dictionary citation or a parallel account, only this relationship continues
    a chain. Each parent was published before its child's excavation.
    """
    parents = {}
    for key in archive.published:
        record = archive.originals[key].event
        if is_publication(record):
            parent = citation(record)
            if parent not in archive.published or archive.published[parent].record_id != record.record_id:
                raise ValueError("Broken record of a reading")
            parents[key] = parent
    extended = set(parents.values())
    chains = []
    for key in parents:
        if key in extended:
            continue
        lineage = [key]
        while lineage[-1] in parents:
            lineage.append(parents[lineage[-1]])
        chains.append(tuple(reversed(lineage)))
    return sorted(chains, key=lambda c: (-len(c), archive.originals[c[0]].event.year))


def milestones(links: list[Thread]) -> list[Thread]:
    """A compact first look. Leave the complete chronology available for browsing."""
    result = []
    seen: set[str] = set()
    for link in links:
        if link.reason in {"same", "life"}:
            continue
        event = link.event
        topic = link.reason if link.reason in {"reversed", "source", "interpreter"} else (
            death_subject(event) or event.kind
        )
        if topic not in seen:
            result.append(link)
            seen.add(topic)
    return result[:5]
