"""Learning from physically present parents, using existing skills and language proficiency."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..character_model.life_stages import LifeStages

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World


def _present_parents(char: Character, world: World) -> list[Character]:
    place = world.character_presence_location_id(char)
    if place is None:
        return []
    parents = []
    for target_id, tags in char.relation_tags.items():
        if "parent" not in tags:
            continue
        parent = world.get_character_by_id(target_id)
        if parent and parent.alive and world.character_presence_location_id(parent) == place:
            parents.append(parent)
    return parents


def _learn_languages(char: Character, parents: list[Character], stages: LifeStages) -> None:
    """Only accrue this year's portion. Returning parents do not backfill missed years."""
    teaching: dict[str, int] = {}
    for parent in parents:
        for language, level in parent.known_languages.items():
            teaching[language] = max(teaching.get(language, 0), level)
    maturity_age = stages.maturity * stages.lifespan
    for language, ceiling in teaching.items():
        current = char.known_languages.get(language, 0)
        if current >= ceiling:
            continue
        previous = int(ceiling * min(1.0, (char.age - 1) / maturity_age))
        target = ceiling if stages.mature(char.age) else int(ceiling * (char.age / maturity_age))
        char.known_languages[language] = min(ceiling, current + target - previous)


def advance_childhood(char: Character, world: World, stages: LifeStages) -> dict[str, str]:
    """Return raw first-lesson details for the aging record, not translated save fields."""
    if not stages.enabled or stages.mature(char.age - 1):
        return {}
    parents = _present_parents(char, world)
    _learn_languages(char, parents, stages)
    if char.skills or stages.stage(char.age) == "child":
        return {}
    # Stable ties must not depend on save key order or consume a simulation draw.
    lessons = [(-level, skill, parent.char_id, parent.name) for parent in parents
               for skill, level in parent.skills.items() if level > 0]
    if not lessons:
        return {}
    _, skill, teacher_id, teacher = min(lessons)
    char.skills[skill] = 1
    return {"skill": skill, "teacher": teacher, "teacher_id": teacher_id}
