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


def _teachers(sim: Simulator) -> Iterator[tuple[Character, str, str, int]]:
    definition = sim.world._setting_bundle.world_definition
    for actor, site in available_readers(sim):
        place = definition.site_seed_by_id(site)
        if not place or not place.language_key or not local_culture(definition, site):
            continue
        language = place.language_key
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


def teaching_options(sim: Simulator, archive: Archive | None = None) -> list[Teaching]:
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
    for actor, site, language, skill in _teachers(sim):
        for key, note in archive.published.items():
            original = archive.originals[key].tablet
            for root in sorted(roots.intersection(note.render_params["chronicle"]["words"])):
                pair = propose(grammar, original, root, language, world.year, cursor, note.record_id, skill)
                if not pair:
                    continue
                lesson, _ = pair
                if not _can_inscribe(grammar, lesson, actor.name, world.year):
                    continue
                options.append(Teaching(sim.elapsed_days, world.year, cursor, key, actor.char_id, site, lesson))
    return options


def teach(sim: Simulator, plan: Teaching) -> WorldEventRecord:
    world = sim.world
    archive = Archive.current(world)
    if not isinstance(plan, Teaching) or plan not in teaching_options(sim, archive):
        raise ValueError("Unavailable or stale teaching")
    teacher = world.get_character_by_id(plan.teacher_id)
    if teacher is None:
        raise ValueError("Missing teacher")
    lesson = plan.lesson
    params = dict(name=teacher.name, location=world.location_name(plan.site), lesson=lesson.to_dict(),
                  player_action=True)
    source = archive.originals[plan.source].tablet
    with study_day(sim):
        # The quotation is inscribed before the community switches its dictionary entry.
        event = sim._record_world_event(
            tr(lesson.summary, **params), kind=TEACHING, summary_key=lesson.summary,
            render_params=params, location_id=plan.site, primary_actor_id=teacher.char_id,
            cause_event_ids=[lesson.publication],
        )
        if not event.tablets:
            raise ValueError("The lesson could not be recorded")
        grammar = scribal_grammar(world)
        loan = grammar.borrowing(lesson.recipient, lesson.root, source_language=source.language_key,
                                 source_root=lesson.root, year=world.year, cursor=plan.cursor,
                                 source_cursor=source.cursor, cause_key=TEACHING, cause_event_id=event.record_id)
        world.language_evolution_history.append(loan)
        return event
