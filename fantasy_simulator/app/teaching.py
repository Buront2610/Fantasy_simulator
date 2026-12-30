"""A local teacher can introduce an old word from a translation into living speech."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterator

from ..character_model.culture import local_culture
from ..chronicles.archive import Archive, Key
from ..chronicles.grammar import FRAMES, scribal_grammar
from ..i18n import tr
from ..language.lexeme import DeletedRoot
from ..language.loan_history import TEACHING
from ..simulation.study_day import study_day
from ..world_language.regional import local_language
from ..world_language.teaching import Lesson, propose
from .archive_visits import available_readers

if TYPE_CHECKING:
    from ..character import Character
    from ..language.grammar import LanguageGrammar
    from ..simulation.engine import Simulator
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class Teaching:
    day: int
    year: int
    cursor: int
    source: Key
    teacher_id: str
    site: str
    lesson: Lesson
    delivery: str | None = None


def _teachers(sim: Simulator) -> Iterator[tuple[Character, str, str, int]]:
    definition = sim.world._setting_bundle.world_definition
    for actor, site in available_readers(sim):
        language = local_language(sim.world, site)
        if not language or not local_culture(definition, site):
            continue
        skill = actor.known_languages.get(language, 0)
        if skill >= 35:
            yield actor, site, language, skill


def _can_inscribe(grammar: LanguageGrammar, lesson: Lesson, speaker: str, year: int) -> bool:
    frame = FRAMES["annals_" + lesson.voice]
    if any(not r.startswith("$") and r not in grammar.lexicon.roots for r in frame.roles.values()):
        return False
    try:
        grammar.utterance(lesson.recipient, frame, year=year, bindings=lesson.bindings(speaker))
    except DeletedRoot:
        return False
    return True


def _sources(archive: Archive, roots: set[str], source: Key | None) -> Iterator[tuple[Key, str, str, bool]]:
    for key, note in archive.published.items():
        if source is not None and key != source:
            continue
        original = archive.originals[key]
        for root in sorted(roots.intersection(note.render_params["chronicle"]["words"])):
            yield key, note.record_id, root, False
            if root == "traveller" and original.tablet.frame_key == "annals_arrival_quote":
                yield key, note.record_id, root, True


def teaching_options(
    sim: Simulator, archive: Archive | None = None, *, source: Key | None = None,
) -> list[Teaching]:
    """Only the public translation travels. The teacher has to speak the language at the lesson site."""
    if sim.get_pending_adventure_choices():
        return []
    world = sim.world
    archive = archive or Archive.current(world)
    definition = world._setting_bundle.world_definition
    roots = {root.root_key for root in definition.semantic_roots if root.part_of_speech == "noun"}
    grammar = scribal_grammar(world)
    cursor = len(world.language_evolution_history)
    options = []
    sources = list(_sources(archive, roots, source))
    if not sources:
        return []
    for actor, site, language, skill in _teachers(sim):
        for key, publication, root, quoted in sources:
            evidence = archive.lesson_sources(publication, site, actor.char_id)
            if not evidence:
                continue
            pair = propose(grammar, archive.originals[key], root, language, world.year, cursor, publication, skill,
                           quoted=quoted, usage=archive.usage, site=site)
            if not pair:
                continue
            lesson, _ = pair
            if not _can_inscribe(grammar, lesson, actor.name, world.year):
                continue
            delivery = evidence[1] if len(evidence) > 1 else None
            options.append(Teaching(sim.elapsed_days, world.year, cursor, key, actor.char_id, site, lesson, delivery))
    return options


def teach(sim: Simulator, plan: Teaching) -> WorldEventRecord:
    world = sim.world
    archive = Archive.current(world)
    if not isinstance(plan, Teaching) or plan not in teaching_options(sim, archive, source=plan.source):
        raise ValueError("Unavailable or stale teaching")
    teacher = world.get_character_by_id(plan.teacher_id)
    if teacher is None:
        raise ValueError("Missing teacher")
    lesson = plan.lesson
    params = dict(name=teacher.name, location=world.location_name(plan.site), lesson=lesson.to_dict(),
                  player_action=True)
    source = archive.originals[plan.source]
    with study_day(sim):
        # The quotation is inscribed before the community switches its dictionary entry.
        event = sim._record_world_event(
            tr(lesson.summary, **params), kind=TEACHING, summary_key=lesson.summary,
            render_params=params, location_id=plan.site, primary_actor_id=teacher.char_id,
            cause_event_ids=list(archive.lesson_sources(lesson.publication, plan.site, plan.teacher_id)),
        )
        if not event.tablets:
            raise ValueError("The lesson could not be recorded")
        grammar = scribal_grammar(world)
        result = propose(grammar, source, lesson.root, lesson.recipient, world.year, plan.cursor,
                         lesson.publication, lesson.fluency, event.record_id, quoted=lesson.quoted,
                         usage=archive.usage, site=plan.site)
        if not result or result[0] != lesson:
            raise ValueError("The published source has changed")
        world.language_evolution_history.append(result[1])
        return event
