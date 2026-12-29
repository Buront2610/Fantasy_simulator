"""A local language in the lore screen and on the texts that attest it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..i18n import tr
from ..world_language.regional import ALIGNMENT, DIALECT
from .chronicle_words import language

if TYPE_CHECKING:
    from ..world import World
    from .ui_context import UIContext


def show_dialect(world: World, key: str, ctx: UIContext) -> None:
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
    speakers = [a for a in world.characters if a.alive and a.known_languages.get(key, 0) >= 35]
    local = sum(world.character_presence_location_id(a) == event.location_id for a in speakers)
    out.print_dim(tr("chronicle.dialect_speakers", count=len(speakers), local=local, site=site))
