"""Show historical speech on physical objects and at repaired crossings."""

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


def repair_loan_lines(world: World, adventure_id: str) -> list[str]:
    receipt = world.assets.operations.get(f"cargo:{adventure_id}:deliver")
    if not receipt or receipt.get("kind") != "road_repair":
        return []
    openings = {event.record_id for event in world.get_events_by_kind("route_reopened")
                if receipt["event_id"] in event.cause_event_ids}
    loans = [change for change in world.language_evolution_history
             if change.kind == "borrowing" and change.cause_event_id in openings]
    if not loans:
        return []
    labels = {lang.language_key: lang.display_name for lang in world.language_engine.language_definitions}
    roots = {root.root_key: root for root in world._setting_bundle.world_definition.semantic_roots}
    lines = []
    for change in loans:
        data = change.payload
        root = roots[data["root_key"]]
        meaning = (root.gloss_ja or root.gloss_en) if get_locale() == "ja" else root.gloss_en
        lines.append(tr("language.road_loan", year=change.year, recipient=labels[change.language_key],
                        meaning=meaning, form=data["form"], source=labels[data["source_language_key"]],
                        original=data["source_form"]))
    return lines
