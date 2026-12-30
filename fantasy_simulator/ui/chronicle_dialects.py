"""A local language in the lore screen and on the texts that attest it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..chronicles.recital import voices
from ..i18n import tr
from ..world_event.rendering import render_event_record
from ..world_language.practice import FLUENT, SPEAKER
from ..world_language.regional import ALIGNMENT, DIALECT
from .chronicle_words import language

if TYPE_CHECKING:
    from ..world import World
    from .ui_context import UIContext


def show_dialect(world: World, key: str, ctx: UIContext, *, publication: str = "") -> None:
    history = world.language_evolution_history
    split = next((c for c in history if c.cause_key == DIALECT and c.language_key == key), None)
    if not split:
        return
    event = world.get_event_by_id(split.cause_event_id)
    if not event or not event.location_id:
        raise ValueError("Missing founding community")
    data = event.render_params["arrival_speech"]
    prior = world.get_event_by_id(data["earlier"])
    if not prior:
        raise ValueError("Missing earlier speaker")
    site = world.location_name(event.location_id)
    out = ctx.out
    out.print_wrapped(tr("chronicle.dialect_origin", year=event.year, site=site, first=prior.year,
                         earlier=prior.render_params["name"], later=event.render_params["name"],
                         donor=language(world, data["donor"]), parent=language(world, data["recipient"]),
                         dialect=language(world, key)))
    roads = [world.get_event_by_id(rid) for rid in data["dialect"]["barriers"]]
    if roads:
        out.print_dim(tr("chronicle.dialect_pass", years=event.year - max(r.year for r in roads if r)))
    else:
        out.print_dim(tr("chronicle.dialect_border"))
    for shift in history:
        if shift.cause_key != ALIGNMENT or shift.cause_event_id != event.record_id:
            continue
        if shift.payload["parameter"] == "clause_order":
            grammar = world.language_engine.grammar_at(history)
            before = grammar.syntax(data["recipient"], cursor=data["cursor"]).clause_order
            out.print_dim(tr("chronicle.dialect_order", before=before, after=shift.payload["value"]))
        else:
            out.print_dim(tr("chronicle." + shift.payload["value"]))
    _show_speakers(world, key, event.location_id, ctx, publication)


def _show_speakers(world: World, key: str, origin: str, ctx: UIContext, publication: str) -> None:
    out = ctx.out
    speakers = [a for a in world.characters if a.alive and a.known_languages.get(key, 0) >= SPEAKER]
    local = sum(world.character_presence_location_id(a) == origin for a in speakers)
    out.print_dim(tr("chronicle.dialect_speakers", count=len(speakers), local=local, site=world.location_name(origin)))
    fluent = sum(a.known_languages[key] >= FLUENT for a in speakers)
    learners = sum(a.alive and 0 < a.known_languages.get(key, 0) < SPEAKER for a in world.characters)
    out.print_dim(tr("chronicle.dialect_learners", fluent=fluent, learners=learners))
    milestones = voices(world, publication, key) if publication else []
    if milestones:
        out.print_heading(tr("chronicle.dialect_chain", count=len(milestones)))
    else:
        milestones = [r for r in world.event_records
                      if r.render_params.get("practice", r.render_params.get("recital", {})).get("language") == key]
        milestones = milestones[-2:]
    for mark in milestones:
        account = render_event_record(mark, world=world)
        if mark.kind == "tablet_recited":
            out.print_wrapped(tr("chronicle.recital_date", year=mark.year, account=account))
        elif mark.location_id:
            out.print_wrapped(tr("chronicle.dialect_witness", year=mark.year,
                                 site=world.location_name(mark.location_id), account=account))
