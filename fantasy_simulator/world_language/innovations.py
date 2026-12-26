"""Turn recorded contact, isolation and local changes into replayable innovations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..language.grammar import LanguageGrammar
from ..language.innovation_rules import CONTACT, LanguageInnovation
from ..language.state import LanguageEvolutionRecord

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class _Context:
    trigger: str
    recipient: str
    donor: str = ""


def _contact(world: World, event: WorldEventRecord) -> _Context | None:
    """Only two attested endpoint languages qualify. Never use the lingua franca fallback."""
    params = event.render_params
    here, there = params.get("from_location_id"), params.get("to_location_id")
    if not isinstance(here, str) or not isinstance(there, str) or here == there:
        return None
    trigger = "route_reopened"
    for cause in world.get_event_causes(event.record_id):
        if cause.kind != "adventure_road_repaired":
            continue
        order = cause.render_params.get("repair", {})
        if not isinstance(order, dict) or order.get("route_id") != params.get("route_id"):
            return None
        ends = (order.get("destination"), order.get("other_end"))
        if ends not in ((here, there), (there, here)):
            return None
        here, there = ends
        trigger = "road_repaired"
        break
    languages = {s.location_id: s.language_key for s in world._setting_bundle.world_definition.site_seeds}
    recipient, donor = languages.get(here), languages.get(there)
    if not recipient:
        return None
    return _Context(trigger, recipient, donor if donor and donor != recipient else "")


def _matching_rules(rules: list[LanguageInnovation], context: _Context) -> list[LanguageInnovation]:
    # More specific rules win regardless of declaration order.
    matching = {}
    triggers = ["route_reopened", "road_repaired"] if context.trigger == "road_repaired" else [context.trigger]
    for trigger in triggers:
        for language in ("", context.recipient):
            for rule in rules:
                if rule.trigger == trigger and rule.language_key == language:
                    matching[rule.kind] = rule
    return [matching[kind] for kind in sorted(matching)]


def _change_payload(grammar: LanguageGrammar, rule: LanguageInnovation, context: _Context) -> dict[str, str] | None:
    target = context.recipient
    data = rule.payload
    if rule.kind == "syntax":
        if not context.donor:
            return None
        parameter = data["parameter"]
        value = getattr(grammar.syntax(context.donor), parameter)
        if value == getattr(grammar.syntax(target), parameter):
            return None
        return {"parameter": parameter, "value": str(value).lower() if isinstance(value, bool) else value}
    if rule.kind == "morphology":
        return grammar.bind_particle(target, data["morpheme_key"])
    word = grammar.compound(target, data["modifier"], data["head"])
    if word.surface == grammar.lexeme(target, data["root_key"]).surface:
        return None
    return {"root_key": data["root_key"], "form": word.surface, "origin_kind": "compound"}


def _derive(
    grammar: LanguageGrammar, rule: LanguageInnovation, context: _Context, event: WorldEventRecord,
) -> LanguageEvolutionRecord | None:
    target = context.recipient
    if rule.kind == "borrowing":
        if not context.donor:
            return None
        root = rule.payload["root_key"]
        loan = grammar.borrowing(target, root, source_language=context.donor, source_root=root,
                                 year=event.year, cause_key=context.trigger, cause_event_id=event.record_id)
        return loan if loan.payload["form"] != grammar.lexeme(target, root).surface else None
    payload = _change_payload(grammar, rule, context)
    if payload is None:
        return None
    return LanguageEvolutionRecord(event.year, target, kind=rule.kind, payload=payload,
                                   cause_key=context.trigger, cause_event_id=event.record_id)


def _event_context(
    world: World, event: WorldEventRecord, rules: list[LanguageInnovation], language_key: str,
) -> _Context | None:
    if not rules or not getattr(event, "kind", ""):
        return None
    triggers = CONTACT if event.kind == "route_reopened" else {event.kind}
    if not any(rule.trigger in triggers for rule in rules):
        return None
    history = world.language_evolution_history
    if event.year > world.year or (history and event.year < history[-1].year):
        return None
    stored = world.get_event_by_id(event.record_id)
    if stored is None or stored.kind != event.kind or stored.year != event.year:
        return None
    return _contact(world, stored) if event.kind == "route_reopened" else _Context(event.kind, language_key)


def apply_innovations(world: World, event: WorldEventRecord, language_key: str) -> LanguageEvolutionRecord | None:
    rules = world._setting_bundle.world_definition.language_innovations
    context = _event_context(world, event, rules, language_key)
    if not context:
        return None
    history = world.language_evolution_history
    planned: list[LanguageEvolutionRecord] = []
    for rule in _matching_rules(rules, context):
        if any(item.language_key == context.recipient and item.kind == rule.kind and (
            item.cause_event_id == event.record_id or event.year - item.year < rule.min_interval_years
        ) for item in history):
            continue
        grammar = world.language_engine.grammar_at([*history, *planned])
        change = _derive(grammar, rule, context, event)
        if change is not None:
            planned.append(change)
    history.extend(planned)
    return planned[0] if planned else None
