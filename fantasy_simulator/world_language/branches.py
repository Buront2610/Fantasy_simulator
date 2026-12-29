"""Register a language at the current world date, without editing the author's bundle."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..language.engine import LanguageEngine
from ..language.forks import create_registration, validate_branch_dates
from ..language.state import LanguageEvolutionRecord, LanguageRuntimeState

if TYPE_CHECKING:
    from ..world import World


def register_daughter_language(
    world: World, *, parent_key: str, language_key: str, display_name: str,
    evolution_interval_years: int | None = None,
    cause_key: str = "runtime_split", cause_event_id: str = "",
) -> LanguageEvolutionRecord:
    """Inherit the parent's history up to this call, not its future or its users.

    Omit the interval to inherit the parent's cadence, or set it to zero to
    disable periodic sound drift. The recorded date is always the world's
    current year; multiple records in that year retain their append order.
    """
    engine = world.language_engine
    parent = next((item for item in engine.language_definitions if item.language_key == parent_key), None)
    if parent is None:
        raise ValueError(f"Unknown parent language: {parent_key}")
    if not world.language_evolution_history and any(
        state != LanguageRuntimeState(key) for key, state in world._language_runtime_states.items()
    ):
        raise ValueError("Cannot date a language split without the history behind the legacy runtime cache")
    record = create_registration(parent, language_key, display_name, world.year, evolution_interval_years)
    record.cause_key = cause_key
    record.cause_event_id = cause_event_id
    next_history = [*world.language_evolution_history, record]
    validate_branch_dates(next_history, world.year)
    candidate = LanguageEngine(
        engine.world_definition, runtime_states=world._language_runtime_states,
        evolution_history=next_history,
    )
    # Validate the graph and cursor before publishing either history or cache.
    candidate.grammar_at(next_history).history.stage(language_key, year=world.year)
    world.language_evolution_history.append(LanguageEvolutionRecord.from_dict(record.to_dict()))
    world._language_engine = candidate
    return record
