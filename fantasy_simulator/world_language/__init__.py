"""Language-specific helpers for ``World``.

Keeps language engine orchestration and endonym/evolution helpers out of the
core world aggregate so ``world.py`` can stay focused on world state wiring.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Sequence

from ..language.engine import LanguageEngine
from ..language.forks import registration_keys
from ..language.utterance import GlossedToken
from ..language.state import LanguageEvolutionRecord, LanguageRuntimeState, LocationNameHistoryRecord
from .innovations import apply_innovations

if TYPE_CHECKING:
    from ..content.setting_bundle import WorldDefinition
    from ..world import World


def language_signature(world_definition: WorldDefinition) -> List[Dict[str, Any]]:
    """Return a stable signature for language evolution semantics.

    Display labels are intentionally excluded so authoring/UI text edits do not
    reset long-running language history.
    """
    signatures = []
    for language in world_definition.languages:
        payload = language.to_dict()
        payload.pop("display_name", None)
        # Mapping equality loses the order in which legacy substitutions run.
        payload["sound_shifts"] = tuple(language.sound_shifts.items())
        signatures.append(payload)
    return signatures


def prune_runtime_states(
    world_definition: WorldDefinition,
    runtime_states: Dict[str, LanguageRuntimeState],
    history: Sequence[LanguageEvolutionRecord] = (),
) -> Dict[str, LanguageRuntimeState]:
    """Drop cache entries not backed by a bundle or a registered split."""
    valid_language_keys = {language.language_key for language in world_definition.languages}
    valid_language_keys.update(registration_keys(history))
    return {
        key: state
        for key, state in runtime_states.items()
        if key in valid_language_keys
    }


def build_language_engine(
    world_definition: WorldDefinition,
    runtime_states: Dict[str, LanguageRuntimeState] | None,
    history: Sequence[LanguageEvolutionRecord] = (),
) -> LanguageEngine:
    """Reuse live states or pass None to rebuild the naming pools from history."""
    return LanguageEngine(world_definition, runtime_states=runtime_states, evolution_history=history)


def resolve_language_display_name(
    language_engine: LanguageEngine,
    *,
    race: str | None = None,
    tribe: str | None = None,
    region: str | None = None,
) -> str | None:
    """Resolve a display-facing language name for an identity selector."""
    language = language_engine.resolve_language(race=race, tribe=tribe, region=region)
    if language is None:
        return None
    return language.display_name


def location_endonym(
    world_definition: WorldDefinition,
    language_engine: LanguageEngine,
    location_id: str,
) -> str | None:
    """Resolve a site-native name or generated endonym for a location."""
    for seed in world_definition.site_seeds:
        if seed.location_id != location_id:
            continue
        native_name = seed.native_name.strip()
        if native_name:
            return native_name
        language_key = seed.language_key
        if not language_key:
            language = language_engine.resolve_language(region=location_id)
            language_key = language.language_key if language is not None else ""
        if not language_key:
            return None
        if seed.toponym_roots:
            form, _ = _semantic_name(language_engine, language_key, seed.toponym_roots)
            name = form.surface[:1].upper() + form.surface[1:]
            for rule in language_engine.runtime_state(language_key).applied_rules:
                name = language_engine.evolve_toponym(language_key, name, rule)
            return name
        return language_engine.generate_toponym(
            language_key,
            seed_key=location_id,
            region_type=seed.region_type,
        )
    return None


def _semantic_name(engine: LanguageEngine, key: str, roots: Sequence[str]) -> tuple[GlossedToken, str]:
    grammar = engine.grammar_at(())
    return grammar.compound(key, roots[0], roots[1]), grammar.history.stage(key).stage_id


def language_status(
    world_definition: WorldDefinition,
    language_engine: LanguageEngine,
    evolution_history: Sequence[LanguageEvolutionRecord],
) -> List[Dict[str, Any]]:
    """Build UI-facing language status summaries."""
    statuses: List[Dict[str, Any]] = []
    for language in language_engine.language_definitions:
        profile = language_engine.profile(language.language_key)
        runtime_state = language_engine.runtime_state(language.language_key)
        effective_rules = language_engine.effective_sound_change_rules(
            language.language_key,
            include_lineage=True,
        )
        recent_records = [
            record.to_dict()
            for record in evolution_history
            if record.language_key == language.language_key
        ][-5:]
        evolution_count = sum(
            1 for record in evolution_history if record.language_key == language.language_key
        )
        statuses.append(
            {
                "language_key": language.language_key,
                "display_name": language.display_name,
                "lineage": list(profile.lineage),
                "sample_given_names": profile.naming_rules.first_names_male[:3],
                "sample_surnames": profile.naming_rules.last_names[:3],
                "sample_forms": {
                    "given_names": profile.naming_rules.first_names_male[:3],
                    "surnames": profile.naming_rules.last_names[:3],
                    "lexicon": profile.lexicon[:5],
                    "toponym": language_engine.generate_toponym(
                        language.language_key,
                        seed_key=f"status:{language.language_key}",
                        region_type="status",
                    ),
                },
                "applied_rules": [rule.to_dict() for rule in runtime_state.applied_rules],
                "effective_rules": [rule.to_dict() for rule in effective_rules],
                "runtime_state": {
                    "applied_rule_count": len(runtime_state.applied_rules),
                    "derived_name_stems": list(runtime_state.derived_name_stems),
                    "derived_toponym_suffixes": list(runtime_state.derived_toponym_suffixes),
                },
                "recent_evolution_records": recent_records,
                "sound_shifts": language_engine.effective_sound_shift_map(language.language_key),
                "evolution_interval_years": int(language.evolution_interval_years),
                "evolution_count": evolution_count,
            }
        )
    return statuses


def evolution_records_for_language(
    evolution_history: Sequence[LanguageEvolutionRecord],
    language_key: str,
) -> List[LanguageEvolutionRecord]:
    """Filter evolution records to a single language."""
    return [
        record
        for record in evolution_history
        if record.language_key == language_key
    ]


def refresh_generated_endonyms(
    *,
    locations: Iterable[Any],
    endonym_resolver,
    stale_endonyms_by_location_id: Dict[str, str] | None = None,
) -> None:
    """Refresh per-location generated endonyms without consuming alias slots."""
    stale_endonyms_by_location_id = stale_endonyms_by_location_id or {}
    for location in locations:
        stale_endonym = stale_endonyms_by_location_id.get(location.id, "")
        endonym = endonym_resolver(location.id)
        if endonym is None and not stale_endonym:
            generated_endonym = getattr(location, "generated_endonym", "")
        else:
            generated_endonym = endonym if endonym and endonym != location.canonical_name else ""
        aliases_to_remove = {value for value in (stale_endonym, generated_endonym) if value}
        if aliases_to_remove:
            location.aliases = [alias for alias in location.aliases if alias not in aliases_to_remove]
        location.generated_endonym = generated_endonym


def seed_initial_location_name_history(world: Any) -> None:
    """Persist current generated or authored local names as the initial name layer."""
    for location in world.grid.values():
        surface = getattr(location, "generated_endonym", "") or world.location_endonym(location.id) or ""
        if not surface or surface == location.canonical_name:
            continue
        record_location_name_history(
            world,
            location_id=location.id,
            surface=surface,
            name_kind="generated_endonym",
            language_key=_language_key_for_location(world, location.id),
            reason_key="initial_world_language",
        )


def location_name_history_for_location(
    name_history: Sequence[LocationNameHistoryRecord],
    location_id: str,
) -> List[LocationNameHistoryRecord]:
    """Return durable name history entries for one location."""
    return [
        record
        for record in name_history
        if record.location_id == location_id
    ]


def record_location_name_history(
    world: Any,
    *,
    location_id: str,
    surface: str,
    name_kind: str,
    language_key: str = "",
    previous_surface: str = "",
    reason_key: str = "",
    source_event_id: str = "",
    year: int | None = None,
) -> None:
    """Append a durable location-name history record unless it is already present."""
    if not location_id or not surface:
        return
    origin, stage = None, ""
    if reason_key in ("initial_world_language", "generated_endonym_refreshed"):
        seed = world.language_engine.world_definition.site_seed_by_id(location_id)
        if seed and seed.toponym_roots:
            form, stage_id = _semantic_name(world.language_engine, language_key, seed.toponym_roots)
            if form.surface.casefold() == surface.casefold():
                origin, stage = form, stage_id
    record = LocationNameHistoryRecord(
        origin=origin, origin_stage=stage, location_id=location_id,
        year=int(getattr(world, "year", 0)) if year is None else year,
        surface=surface,
        name_kind=name_kind,
        language_key=language_key,
        previous_surface=previous_surface,
        reason_key=reason_key,
        source_event_id=source_event_id,
    )
    if record in world.location_name_history:
        return
    world.location_name_history.append(record)


def refresh_world_generated_endonyms(
    world: Any,
    *,
    stale_endonyms_by_location_id: Dict[str, str] | None = None,
    reason_key: str = "generated_endonym_refreshed",
    source_event_id: str = "",
) -> None:
    """Rebuild structural endonyms; only deliberate bundle changes create history."""
    locations = [
        site for site in world.grid.values()
        if stale_endonyms_by_location_id is None or site.id in stale_endonyms_by_location_id
    ]
    definition = world._setting_bundle.world_definition
    refresh_generated_endonyms(
        locations=locations,
        endonym_resolver=lambda key: location_endonym(definition, world.language_engine, key),
        stale_endonyms_by_location_id=stale_endonyms_by_location_id,
    )
    if stale_endonyms_by_location_id is None:
        return
    for site in locations:
        previous = stale_endonyms_by_location_id.get(site.id, "")
        if not site.generated_endonym or site.generated_endonym == previous:
            continue
        record_location_name_history(
            world,
            location_id=site.id,
            surface=site.generated_endonym,
            name_kind="generated_endonym",
            language_key=_language_key_for_location(world, site.id),
            previous_surface=previous,
            reason_key=reason_key,
            source_event_id=source_event_id,
        )


def evolve_existing_endonyms(world: "World", record: LanguageEvolutionRecord) -> None:
    """Apply one new rule to the attested place names, not to a fresh random draw.

    In particular, a migrated save may have a perfectly valid older surface
    for which the current generation algorithm cannot reconstruct a stem.
    """
    rule = record.to_rule_definition()
    if rule is None:
        return
    for seed in world._setting_bundle.world_definition.site_seeds:
        if seed.native_name.strip():
            continue
        language_key = seed.language_key or _language_key_for_location(world, seed.location_id)
        if language_key != record.language_key:
            continue
        site = world.get_location_by_id(seed.location_id)
        if site is None:
            continue
        previous = site.generated_endonym or site.canonical_name
        current = world.language_engine.evolve_toponym(language_key, previous, rule)
        if previous == current:
            continue
        site.generated_endonym = current if current != site.canonical_name else ""
        site.aliases = [alias for alias in site.aliases if alias not in (previous, current)]
        record_location_name_history(
            world,
            location_id=site.id,
            surface=current,
            name_kind="generated_endonym",
            language_key=language_key,
            previous_surface=previous,
            reason_key=record.cause_key or "yearly_language_evolution",
            source_event_id=record.cause_event_id,
            year=record.year,
        )


def derive_evolution_record(
    language_engine: LanguageEngine,
    *,
    language_key: str,
    year: int,
    evolution_history: Sequence[LanguageEvolutionRecord],
    cause_key: str = "",
) -> LanguageEvolutionRecord | None:
    """Ask the language engine for the next historical change event."""
    return language_engine.derive_evolution_record(
        language_key,
        year=year,
        evolution_history=evolution_history,
        cause_key=cause_key,
    )


def apply_evolution_record(
    language_engine: LanguageEngine,
    runtime_states: Dict[str, LanguageRuntimeState],
    record: LanguageEvolutionRecord,
) -> Dict[str, LanguageRuntimeState] | None:
    """Apply a change record and return an updated runtime-state snapshot."""
    changed = language_engine.apply_evolution_record(record)
    if not changed:
        return None
    snapshot = language_engine.runtime_states_snapshot()
    # Keep empty entries from historical saves, not incidental reads of a
    # previously unused profile or status screen in this session.
    for key, state in runtime_states.items():
        if key not in snapshot and state == LanguageRuntimeState(language_key=key):
            snapshot[key] = state
    return snapshot


def evolution_record_with_cause(
    record: LanguageEvolutionRecord,
    *,
    cause_key: str = "",
    cause_event_id: str = "",
) -> LanguageEvolutionRecord:
    """Return a copy of *record* annotated with a historical cause."""
    payload = record.to_dict()
    payload["cause_key"] = cause_key
    payload["cause_event_id"] = cause_event_id
    return LanguageEvolutionRecord.from_dict(payload)


def apply_language_evolution_from_event(
    world: Any,
    record: Any,
    *,
    language_key: str | None = None,
    cause_key: str = "",
) -> LanguageEvolutionRecord | None:
    """Keep the sound return contract and expose the first other change when sound is unchanged."""
    resolved_language_key = language_key or _language_key_for_world_event(world, record)
    if not resolved_language_key:
        return None
    already_applied = any(
        item.cause_event_id == record.record_id and (
            item.language_key == resolved_language_key or item.kind != "sound"
        )
        for item in world.language_evolution_history
    )
    if already_applied:
        return None
    if world.language_evolution_history and record.year < world.language_evolution_history[-1].year:
        return None
    if record.year > world.year and any(item.kind != "sound" for item in world.language_evolution_history):
        return None
    sound = _apply_event_sound(world, record, resolved_language_key, cause_key)
    innovation = apply_innovations(world, record, resolved_language_key)
    return sound or innovation


def _apply_event_sound(
    world: Any, record: Any, resolved_language_key: str, cause_key: str,
) -> LanguageEvolutionRecord | None:
    resolved_cause_key = cause_key or _cause_key_for_world_event(record)
    derived = derive_evolution_record(
        world.language_engine,
        language_key=resolved_language_key,
        year=record.year,
        evolution_history=world.language_evolution_history,
        cause_key=resolved_cause_key,
    )
    if derived is None:
        return None
    caused_record = evolution_record_with_cause(
        derived,
        cause_key=resolved_cause_key,
        cause_event_id=record.record_id,
    )
    if not world._apply_language_evolution_record(caused_record):
        return None
    world.language_evolution_history.append(caused_record)
    evolve_existing_endonyms(world, caused_record)
    return caused_record


def _language_key_for_world_event(world: Any, record: Any) -> str:
    location_id = _location_id_for_world_event(world, record)
    if isinstance(location_id, str) and location_id:
        for seed in world._setting_bundle.world_definition.site_seeds:
            if seed.location_id == location_id and seed.language_key:
                return seed.language_key
        language = world.language_engine.resolve_language(region=location_id)
        if language is not None:
            return language.language_key
    language = world.language_engine.resolve_language()
    return language.language_key if language is not None else ""


def _location_id_for_world_event(world: Any, record: Any) -> str:
    render_params = getattr(record, "render_params", {})
    location_id = None
    if isinstance(render_params, dict):
        location_id = (
            render_params.get("location_id")
            or render_params.get("from_location_id")
            or _first_location_id(render_params.get("location_ids"))
            or _first_location_id(render_params.get("endpoint_location_ids"))
        )
    if not isinstance(location_id, str) or not location_id:
        location_id = getattr(record, "location_id", None)
    if not isinstance(location_id, str) or not location_id:
        location_id = _first_location_tag(getattr(record, "tags", []))
    if not isinstance(location_id, str) or not location_id:
        return ""
    return world.normalize_location_id(location_id) or location_id


def _first_location_id(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    for item in value:
        if isinstance(item, str) and item:
            return item
    return ""


def _first_location_tag(tags: Any) -> str:
    if not isinstance(tags, list):
        return ""
    prefix = "location:"
    for tag in tags:
        if isinstance(tag, str) and tag.startswith(prefix):
            return tag[len(prefix):]
    return ""


def _cause_key_for_world_event(record: Any) -> str:
    render_params = getattr(record, "render_params", {})
    if isinstance(render_params, dict):
        cause_key = render_params.get("cause_key") or render_params.get("reason_key")
        if isinstance(cause_key, str):
            return cause_key
    return getattr(record, "kind", "")


def maybe_evolve_languages_for_year(
    *,
    world_definition: WorldDefinition,
    language_engine: LanguageEngine,
    language_origin_year: int,
    evolution_history: List[LanguageEvolutionRecord],
    runtime_states: Dict[str, LanguageRuntimeState],
    year: int,
) -> tuple[List[LanguageEvolutionRecord], Dict[str, LanguageRuntimeState], bool]:
    """Advance language history for a simulation year if intervals match."""
    changed = False
    next_history = list(evolution_history)
    next_runtime_states = dict(runtime_states)
    if next_history and next_history[-1].year > year:
        return next_history, next_runtime_states, False
    for language in language_engine.language_definitions:
        interval = int(language.evolution_interval_years)
        origin = language_engine.evolution_origin_year(language.language_key, language_origin_year)
        if interval <= 0 or year <= origin:
            continue
        if (year - origin) % interval != 0:
            continue
        already_applied = any(
            record.kind == "sound" and record.year == year and record.language_key == language.language_key
            for record in next_history
        )
        if already_applied:
            continue
        record = derive_evolution_record(
            language_engine,
            language_key=language.language_key,
            year=year,
            evolution_history=next_history,
        )
        if record is None:
            continue
        updated_runtime_states = apply_evolution_record(language_engine, next_runtime_states, record)
        if updated_runtime_states is None:
            continue
        next_runtime_states = updated_runtime_states
        next_history.append(record)
        changed = True
    return next_history, next_runtime_states, changed


def advance_world_languages_for_year(world: Any, year: int) -> None:
    """Coordinate yearly language evolution for a world aggregate."""
    next_history, next_runtime_states, changed = maybe_evolve_languages_for_year(
        world_definition=world._setting_bundle.world_definition,
        language_engine=world.language_engine,
        language_origin_year=world.language_origin_year,
        evolution_history=world.language_evolution_history,
        runtime_states=world._language_runtime_states,
        year=year,
    )
    previous_count = len(world.language_evolution_history)
    world.language_evolution_history = next_history
    world._language_runtime_states = next_runtime_states
    if changed:
        for record in next_history[previous_count:]:
            evolve_existing_endonyms(world, record)


def _language_key_for_location(world: Any, location_id: str) -> str:
    for seed in world._setting_bundle.world_definition.site_seeds:
        if seed.location_id == location_id and seed.language_key:
            return seed.language_key
    language = world.language_engine.resolve_language(region=location_id)
    return language.language_key if language is not None else ""
