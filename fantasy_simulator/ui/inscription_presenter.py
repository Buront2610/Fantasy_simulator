"""Show historical speech on physical objects and at repaired crossings."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..assets.models import Artifact, AssetRef
from ..i18n import get_locale, tr
from ..language.loan_history import loan_at
from ..world_event.rendering import render_event_record
from ..world_history.arrivals import journey_origin, recorded_approach
from ..world_history.repairs import RepairHistory, repair_history, surviving_road_word
from ..world_language.inscriptions import FULL_TEXT_SCORE, WORD_SCORE, InscriptionReading, grammar_for, reading_for
from ..world_language.studies import saved_reading

if TYPE_CHECKING:
    from ..language.state import LanguageEvolutionRecord
    from ..world import World


def lesson_word(reading: InscriptionReading, root: str) -> str:
    for token in reading.text.tokens:
        labels = token.glosses_ja if get_locale() == "ja" else token.glosses
        if root in token.root_keys:
            return labels[token.root_keys.index(root)]
    raise ValueError("Missing lesson word")


def survey_hint(
    world: World, reading: InscriptionReading, root: str, arrival_id: str | None, closure_id: str | None = None,
) -> str:
    word = lesson_word(reading, root)
    if root == "road":
        return tr("study.road_clue", word=word)
    arrival = world.get_event_by_id(arrival_id) if arrival_id else None
    if arrival is None:
        raise ValueError("Missing witness for survey")
    if root == "gate":
        via = recorded_approach(arrival, world.event_records)
        closure = world.get_event_by_id(closure_id) if closure_id else None
        if not via or not closure:
            raise ValueError("Missing approach or closure for gate survey")
        return tr("study.gate_clue", word=word, via=world.location_name(via.origin),
                  year=arrival.year, month=arrival.month, day=arrival.day,
                  closed_year=closure.year, closed_month=closure.month, closed_day=closure.day)
    if origin := journey_origin(arrival):
        return tr("study.journey_clue", word=word, via=world.location_name(origin),
                  year=arrival.year, month=arrival.month, day=arrival.day)
    return tr("study.local_clue", word=word, year=arrival.year, month=arrival.month, day=arrival.day)


def study_plan(world: World, note_id: str, root: str | None) -> str:
    note = world.get_event_by_id(note_id)
    if not note:
        raise ValueError("Missing study source")
    if root is None:
        return tr("study.seek_original")
    word = lesson_word(saved_reading(note), root)
    return tr("study.plan", reader=note.render_params["reader"], word=word,
              year=note.year, month=note.month, day=note.day)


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
    reading = reading_for(world, item, actor)
    if reading is None:
        result.append(tr("assets.inscription_uncertain"))
    elif reading.proficiency >= FULL_TEXT_SCORE:
        _, segments, glosses, translation = reading.text.lines(get_locale())
        result.extend([segments, glosses, tr("assets.inscription_gloss", text=translation)])
    elif reading.proficiency >= WORD_SCORE:
        result.append(tr("assets.inscription_partial", text=reading.partial_gloss(get_locale())))
    else:
        result.append(tr("assets.inscription_unread"))
    return result


def repair_loan_lines(world: World, adventure_id: str) -> list[str]:
    row = next((r for r in repair_history(world) if r.work.render_params["adventure_id"] == adventure_id), None)
    return _loan_lines(world, row.loans) if row else []


def repair_history_lines(world: World, row: RepairHistory, *, include_survey: bool = True) -> list[str]:
    """Keep a past crossing and a later closure visible together."""
    work = render_event_record(row.work, world=world)
    lines = [tr("repair.history", year=row.work.year, work=work, status=tr(f"repair.status_{row.status}"))]
    if include_survey and row.survey:
        lines.insert(0, render_event_record(row.survey, world=world))
    if row.decision:
        lines.append(render_event_record(row.decision, world=world))
    if row.first_crossing:
        crossing = render_event_record(row.first_crossing, world=world)
        lines.append(tr("repair.witness", year=row.first_crossing.year, crossing=crossing))
    else:
        lines.append(tr("repair.unconfirmed"))
    return lines + _loan_lines(world, row.loans)


def _loan_lines(world: World, loans: tuple[LanguageEvolutionRecord, ...]) -> list[str]:
    if not loans:
        return []
    labels = {lang.language_key: lang.display_name for lang in world.language_engine.language_definitions}
    roots = {root.root_key: root for root in world._setting_bundle.world_definition.semantic_roots}
    grammar = grammar_for(world)
    lines = []
    for change in loans:
        data = change.payload
        root = roots[data["root_key"]]
        meaning = (root.gloss_ja or root.gloss_en) if get_locale() == "ja" else root.gloss_en
        loan = loan_at(grammar, world.language_evolution_history.index(change) + 1)
        form = data["form"]
        if loan.previous:
            form = tr("language.loan_pair", previous=loan.previous.surface, borrowed=form)
        lines.append(tr("language.road_loan", year=change.year, recipient=labels[change.language_key],
                        meaning=meaning, form=form, source=labels[data["source_language_key"]],
                        original=data["source_form"]))
        if surviving := surviving_road_word(world, grammar, loan):
            older = surviving.transfer
            builder = surviving.work.render_params.get("name") or tr("rumor_someone")
            lines.append(tr("language.loan_survives", name=builder,
                            year=older.change.year, language=labels[older.change.language_key],
                            original=older.source.surface, borrowed=older.change.payload["form"],
                            today=surviving.current_form))
    return lines
