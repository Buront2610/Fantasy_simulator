"""Turn recorded contact, isolation and local changes into replayable innovations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

from ..language.grammar import LanguageGrammar
from ..language.history_validation import validate_language_history
from ..language.innovation_rules import (
    FIELDS, MEDICINE_CONTACT, MIGRATION_CONTACT, ROAD_CONTACT, SPOKEN_LOANS, TRIGGERS, LanguageInnovation,
)
from ..language.loan_history import TEACHING
from ..language.state import LanguageEvolutionRecord
from ..world_event.queries import recent_record, recent_records
from .arrivals import earlier_arrival, repeated_arrival
from .medicine import attested_exchange
from .regional import language_at, validate_dialects
from .teaching import validate_lessons

if TYPE_CHECKING:
    from ..content.setting_bundle_schema import WorldDefinition
    from ..world import World
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class _Context:
    trigger: str
    recipient: str
    donor: str = ""


def _contact(
    definition: WorldDefinition, event: WorldEventRecord, causes: list[WorldEventRecord],
    history: Sequence[LanguageEvolutionRecord],
) -> _Context | None:
    """Only two attested endpoint languages qualify. Never use the lingua franca fallback."""
    params = event.render_params
    here, there = params.get("from_location_id"), params.get("to_location_id")
    if not isinstance(here, str) or not isinstance(there, str) or here == there:
        return None
    trigger = "route_reopened"
    for cause in causes:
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
    recipient, donor = language_at(definition, history, here), language_at(definition, history, there)
    if not recipient:
        return None
    return _Context(trigger, recipient, donor if donor and donor != recipient else "")


def _recorded_context(
    definition: WorldDefinition, events: dict[str, WorldEventRecord],
    event: WorldEventRecord, change: LanguageEvolutionRecord,
    history: Sequence[LanguageEvolutionRecord],
) -> _Context:
    context: _Context | None
    if event.kind in SPOKEN_LOANS:
        if event.kind == MEDICINE_CONTACT:
            exchange = attested_exchange(definition, event, history)
        else:
            exchange = repeated_arrival(event, events.get(earlier_arrival(event)))
        if change.kind != "borrowing" or not exchange or change.payload.get("root_key") != SPOKEN_LOANS[event.kind]:
            raise ValueError("Invalid word or missing speaker at contact")
        donor, recipient = exchange
        context = _Context(event.kind, recipient, donor)
    elif event.kind == "route_reopened":
        causes = [events[key] for key in event.cause_event_ids if key in events]
        context = _contact(definition, event, causes, history)
    else:
        if change.kind in ("syntax", "borrowing"):
            raise ValueError("Language innovation requires contact")
        return _Context(event.kind, change.language_key)
    if context is None or change.language_key != context.recipient:
        raise ValueError("Language innovation has no matching contact")
    if change.kind == "borrowing" and change.payload["source_language_key"] != context.donor:
        raise ValueError("Language borrowing has no matching donor at this contact")
    return context


def _verify_result(
    grammar: LanguageGrammar, index: int, change: LanguageEvolutionRecord, context: _Context, event: WorldEventRecord,
) -> None:
    # The trigger may no longer be enabled. Use only the recipe recorded at the time.
    if change.kind == "lexical":
        # Earlier compounds lack their parts. New ones have already been recomputed by history_validation.
        if change.payload.get("origin_kind") != "compound":
            raise ValueError("Language innovation requires a compound")
        return
    fields = FIELDS.get(change.kind)
    if not fields or not fields <= change.payload.keys():
        raise ValueError("Invalid language innovation parameters")
    rule = LanguageInnovation(context.trigger, change.kind, 1, {key: change.payload[key] for key in fields})
    expected = _derive(grammar, rule, context, event, cursor=index)
    if expected is None:
        raise ValueError("Language innovation has no effect at this date")
    if change.kind == "borrowing":
        # history_validation has checked this ID, including accepted legacy spellings.
        expected.payload["source_stage_id"] = change.payload["source_stage_id"]
    if expected.payload != change.payload:
        raise ValueError("Language innovation cannot be derived from the recorded contact or stage")


def validate_world_language_history(world: World, definition: WorldDefinition) -> None:
    """Check the history and its event sources against the same grammar snapshot."""
    history = world.language_evolution_history
    grammar = validate_language_history(definition, history, world.year)
    validate_dialects(definition, grammar, world.event_records)
    validate_lessons(definition, grammar, world.event_records)
    if grammar is None:
        return
    changes = [(i, c) for i, c in enumerate(history)
               if c.kind != "sound" and (c.cause_key in TRIGGERS or c.cause_event_id)]
    if not changes:
        return
    # Imported sound changes predate event-backed innovations. A user-authored
    # grammar history can also be independent of this world's event stream.
    events = {record.record_id: record for record in world.event_records}
    seen = set()
    for index, change in changes:
        event = events.get(change.cause_event_id)
        if event is None or event.year != change.year:
            raise ValueError("Language innovation has no matching event at that date")
        if change.cause_key not in TRIGGERS:
            continue
        context = _recorded_context(definition, events, event, change, history[:index])
        identity = (event.record_id, change.language_key, change.kind)
        if change.cause_key != context.trigger or identity in seen:
            raise ValueError("Language innovation conflicts with its trigger")
        _verify_result(grammar, index, change, context, event)
        seen.add(identity)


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


def _change_payload(
    grammar: LanguageGrammar, rule: LanguageInnovation, context: _Context, cursor: int | None,
) -> dict[str, str] | None:
    target = context.recipient
    data = rule.payload
    if rule.kind == "syntax":
        if not context.donor:
            return None
        parameter = data["parameter"]
        value = getattr(grammar.syntax(context.donor, cursor=cursor), parameter)
        if value == getattr(grammar.syntax(target, cursor=cursor), parameter):
            return None
        return {"parameter": parameter, "value": str(value).lower() if isinstance(value, bool) else value}
    if rule.kind == "morphology":
        return grammar.bind_particle(target, data["morpheme_key"], cursor=cursor)
    word = grammar.compound(target, data["modifier"], data["head"], cursor=cursor)
    if word.surface == grammar.lexeme(target, data["root_key"], cursor=cursor).surface:
        return None
    return {**data, "form": word.surface, "origin_kind": "compound"}


def _derive(
    grammar: LanguageGrammar, rule: LanguageInnovation, context: _Context, event: WorldEventRecord,
    *, cursor: int | None = None,
) -> LanguageEvolutionRecord | None:
    target = context.recipient
    if rule.kind == "borrowing":
        if not context.donor:
            return None
        root = rule.payload["root_key"]
        loan = grammar.borrowing(target, root, source_language=context.donor, source_root=root,
                                 year=event.year, cause_key=context.trigger, cause_event_id=event.record_id,
                                 cursor=cursor)
        previous = grammar.lexeme(target, root, cursor=cursor)
        return loan if loan.payload["form"] != previous.surface else None
    payload = _change_payload(grammar, rule, context, cursor)
    if payload is None:
        return None
    return LanguageEvolutionRecord(event.year, target, kind=rule.kind, payload=payload,
                                   cause_key=context.trigger, cause_event_id=event.record_id)


def _event_context(
    world: World, event: WorldEventRecord, rules: list[LanguageInnovation], language_key: str,
) -> _Context | None:
    if not rules or not getattr(event, "kind", ""):
        return None
    triggers = ROAD_CONTACT if event.kind == "route_reopened" else {event.kind}
    if not any(rule.trigger in triggers for rule in rules):
        return None
    history = world.language_evolution_history
    if event.year > world.year or (history and event.year < history[-1].year):
        return None
    stored = recent_record(world.event_records, event.record_id)
    if stored is None or stored.kind != event.kind or stored.year != event.year:
        return None
    if stored.kind == MIGRATION_CONTACT:
        earlier = earlier_arrival(stored)
        if not earlier:
            return None
        exchange = repeated_arrival(stored, recent_record(world.event_records, earlier))
        return _Context(MIGRATION_CONTACT, exchange[1], exchange[0]) if exchange else None
    if stored.kind == MEDICINE_CONTACT:
        mission = stored.render_params.get("adventure_id")
        receipt = world.assets.operations.get(f"cargo:{mission}:deliver", {})
        if receipt.get("kind") != "medicine_used" or receipt.get("event_id") != stored.record_id:
            return None
        exchange = attested_exchange(world._setting_bundle.world_definition, stored, history)
        return _Context(MEDICINE_CONTACT, exchange[1], exchange[0]) if exchange else None
    if stored.kind == "route_reopened":
        causes = recent_records(world.event_records, stored.cause_event_ids)
        return _contact(world._setting_bundle.world_definition, stored, causes, history)
    return _Context(stored.kind, language_key)


def apply_innovations(world: World, event: WorldEventRecord, language_key: str) -> LanguageEvolutionRecord | None:
    rules = world._setting_bundle.world_definition.language_innovations
    context = _event_context(world, event, rules, language_key)
    if not context:
        return None
    history = world.language_evolution_history
    planned: list[LanguageEvolutionRecord] = []
    for rule in _matching_rules(rules, context):
        if any(item.language_key == context.recipient and item.kind == rule.kind and (
            item.cause_event_id == event.record_id or (
                # Lessons have their own interval per noun. They never postpone a road or spoken loan.
                item.cause_key != TEACHING
                and SPOKEN_LOANS.get(item.cause_key) == SPOKEN_LOANS.get(context.trigger)
                and event.year - item.year < rule.min_interval_years
            )
        ) for item in history):
            continue
        grammar = world.language_engine.grammar_at([*history, *planned])
        change = _derive(grammar, rule, context, event)
        if change is not None:
            planned.append(change)
    history.extend(planned)
    return planned[0] if planned else None
