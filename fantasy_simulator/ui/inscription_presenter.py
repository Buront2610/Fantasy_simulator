"""Reader-dependent overlay; physical text stays visible and unmodified."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..assets.models import Artifact, AssetRef
from ..i18n import get_locale, tr
from ..world_language.inscriptions import read_inscription

if TYPE_CHECKING:
    from ..world import World


def inscription_lines(world: World, item: Artifact, subject: AssetRef) -> list[str]:
    if not item.inscription_stage or not item.inscription_language or item.creation_year is None:
        return []
    result = [tr("assets.inscription_origin", language=item.inscription_language,
                 year=item.creation_year, stage=":".join(item.inscription_stage.split(":")[:2]))]
    if subject.kind != "character" or item.custodian != subject:
        return result
    actor = world.get_character_by_id(subject.reference_id)
    if actor is None or not actor.alive:
        return result
    reading = read_inscription(world, item, actor.known_languages)
    if reading is None:
        result.append(tr("assets.inscription_uncertain"))
    elif reading.proficiency >= 75:
        _, segments, glosses, translation = reading.text.lines(get_locale())
        result.extend([segments, glosses, tr("assets.inscription_gloss", text=translation)])
    elif reading.proficiency >= 35:
        result.append(tr("assets.inscription_partial", text=reading.partial_gloss(get_locale())))
    else:
        result.append(tr("assets.inscription_unread"))
    return result
