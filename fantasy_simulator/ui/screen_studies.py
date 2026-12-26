"""Browse dated readings, then optionally spend one day on a new observation."""

from __future__ import annotations

from ..i18n import get_locale, tr
from ..simulation import Simulator
from ..simulation.inscription_studies import StudyOption, study_inscription, study_options
from ..world import World
from ..world_event.models import WorldEventRecord
from ..world_event.rendering import render_event_record
from ..world_language.inscriptions import InscriptionReading
from ..world_language.studies import saved_reading
from .screen_input import _get_numeric_choice
from .ui_context import UIContext


def _meaning(reading: InscriptionReading, root: str) -> str:
    for token in reading.text.tokens:
        labels = token.glosses_ja if get_locale() == "ja" else token.glosses
        if root in token.root_keys:
            return labels[token.root_keys.index(root)]
    raise ValueError("Missing lesson word")


def _gloss(reading: InscriptionReading) -> str:
    if reading.proficiency >= 75:
        return tr("assets.inscription_gloss", text=reading.text.translation(get_locale()))
    if reading.words:
        return tr("assets.inscription_partial", text=reading.partial_gloss(get_locale()))
    return tr("assets.inscription_unread")


def _print_note(world: World, ctx: UIContext, note: WorldEventRecord) -> None:
    reading = saved_reading(note)
    ctx.out.print_line(tr("study.entry", year=note.year, month=note.month, day=note.day,
                          site=world.location_name(note.location_id or ""),
                          report=render_event_record(note, world=world)))
    ctx.out.print_dim(f"  {_gloss(reading)}")
    if note.secondary_actor_ids:
        meaning = _meaning(reading, note.render_params["taught_root"])
        ctx.out.print_line(tr("study.memory", word=meaning, name=note.render_params["pupil"]))


def _show_history(world: World, ctx: UIContext) -> None:
    groups: dict[str, list[WorldEventRecord]] = {}
    for note in world.get_events_by_kind("inscription_studied"):
        groups.setdefault(note.render_params["artifact_id"], []).append(note)
    for key, records in groups.items():
        item = world.assets.artifacts[key]
        ctx.out.print_heading(tr("study.source", site=world.location_name(item.origin_site_id),
                                 year=item.creation_year, text=item.inscription))
        for record in records:
            _print_note(world, ctx, record)


def _describe_option(world: World, option: StudyOption) -> str:
    reader = world.get_character_by_id(option.reader_id)
    if reader is None:
        raise ValueError("Missing inscription reader")
    site = world.location_name(option.site_id)
    if option.survey:
        return tr("study.survey", name=reader.name, site=site,
                  destination=world.location_name(option.survey.destination))
    if option.pupil_id and option.taught_root:
        pupil = world.get_character_by_id(option.pupil_id)
        if pupil:
            return tr("study.teach", name=reader.name, pupil=pupil.name, site=site,
                      word=_meaning(option.reading, option.taught_root))
    return tr("study.record", name=reader.name, site=site)


def show_studies(sim: Simulator, ctx: UIContext) -> bool:
    out = ctx.out
    out.print_heading(tr("study.menu"))
    _show_history(sim.world, ctx)
    if sim.get_pending_adventure_choices():
        out.print_warning(tr("auto_pause_pending_decision"))
        return False
    options = study_options(sim)
    if not options:
        out.print_dim(tr("study.none"))
        return False
    out.print_line(tr("study.cost"))
    for index, option in enumerate(options, 1):
        out.print_line(f"{index}. {_describe_option(sim.world, option)}")
        out.print_dim(f"   {option.reading.text.surface}   {_gloss(option.reading)}")
    selected = _get_numeric_choice(tr("study.prompt"), len(options), ctx=ctx, retry=True)
    if selected is None:
        return False
    note = study_inscription(sim, options[selected])
    _print_note(sim.world, ctx, note)
    return True
