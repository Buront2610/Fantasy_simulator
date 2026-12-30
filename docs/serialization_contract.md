# Serialization Contract

This document records the save/load conflict rules that must remain stable while
the world model is split across typed helpers and compatibility adapters.

## Scope

- Save payloads are JSON and are versioned by top-level `schema_version`.
- `fantasy_simulator.persistence.migrations.CURRENT_VERSION` is the code source
  of truth for the current save schema.
- `Simulator.to_dict()` writes the roster alongside `World.to_dict(validate_characters=True)`.
  Hydration passes the roster to `World.from_dict(..., character_data=...)` before
  final normalization. An empty list means there are no characters. A standalone
  world omits the roster and validates its own evidence, including repair and
  study receipts, without requiring those characters.
- New games seeded with `0` remain deterministic. An omitted seed initializes
  both random streams independently. If a legacy state is missing or unusable,
  restore a reproducible fallback for that stream alone. This cannot recover a
  lost sequence. Keep the iteration order of legacy `sound_shifts` when
  rewriting JSON. Skill choices use primary job skills in the order declared
  followed by remaining skills in lexical order.
- `load_simulation()` applies migrations before hydrating `Simulator` and
  `World`.
- The top-level `locale` is a display preference, not world state.
  The file loader restores it only after successful hydration by default (the
  CLI behavior). Both file-loader variants accept `restore_locale=False`;
  `Simulator.from_dict()` does not switch languages. Saving writes the active
  display language, including an explicit `use_locale()` scope if present.

## Canonical Sources

When duplicated or overlapping serialized fields exist, hydration must follow
this precedence:

- World events: `world.event_records` beats top-level `history` and
  `world.event_log`.
- Display event log: project from `world.event_records`. Legacy
  `world.event_log` input is migration-only and is lifted into event records
  before hydration.
- Event rendering: `WorldEventRecord.summary_key` plus JSON-compatible
  `render_params` is the locale-aware display source when present.
  `description` remains the compatibility fallback text.
  For new structured records, `description` may reflect the locale active when
  the record was created; durable display should prefer `summary_key` and
  semantic `render_params` whenever those fields exist.
  Production display may fall back to `description`; strict rendering paths
  should raise on missing translation keys or params when validating contracts.
- Event causality: `WorldEventRecord.cause_event_ids` is the canonical direct
  cause edge list for query and health checks. Existing
  `render_params["cause_event_id"]` and `render_params["cause_event_ids"]`
  remain compatibility inputs and are normalized into `cause_event_ids` at the
  record boundary.
- Event record order: `world.event_records` is canonical insertion order.
  Projections that need current state consume that order unless a projection
  explicitly documents and tests a stable sort key.
- Event visibility/querying: location queries are derived from canonical record
  metadata, including `location_id`, `location:*` tags, `render_params`
  location IDs (`location_id`, `from_location_id`, `to_location_id`,
  `endpoint_location_ids`), and location-targeted impacts.
- Removed legacy event payloads: `legacy_event_result` and
  `legacy_event_log_entry` may appear in older saves, but current hydration
  ignores them and current serialization never writes them.
- Language evolution: `world.language_evolution_history` beats
  `world.language_runtime_states`.
- Regional annals use the embedded world definition's optional
  `regional_annals` flag. An absent flag preserves shared research and
  language-wide adoption. Rebuild local vocabulary, copies available at
  each desk, earlier deaths and rehearsed verbs from dated events in
  ledger order. Retain the founding contacts, relevant road closures,
  transfers and their citations across history compaction. A tablet's
  `retained` entries record the local exceptions to the vocabulary at
  its original cursor. Omit empty exceptions to preserve legacy seals.
- Bundle-backed world structure: embedded `world.setting_bundle` site/route
  seeds beat serialized structure; serialized route/grid data may overlay
  runtime state only after validation.
- Bundle-backed terrain: derived terrain cells are omitted. Canonical
  `terrain_cell_mutated` records are the preferred sparse overlay for
  single-cell runtime mutations; a complete `terrain_map` snapshot is still
  emitted when current terrain cannot be rebuilt from bundle terrain plus those
  canonical records.
- Route graph shape: bundle `route_seeds` define the canonical graph when a
  bundle is active. An explicit empty route list means intentionally
  disconnected travel, not "infer default roads".
- Generated endonyms: active bundle plus language runtime/history beats
  serialized `generated_endonym`, except for legacy saves or incompatible grids.

## Conflict Rules

- Current-schema saves with `world.event_records` ignore stale serialized
  `world.event_log` lines. The event log is a read-only compatibility view
  projected from canonical records.
- New world-change APIs are idempotent: if the requested state already matches
  the current state, they do not append a canonical `world_change` record.
- World-change runtime mutations are transactional with canonical recording:
  if recording the `WorldEventRecord` fails, route state and location
  rename/control/terrain runtime state must be restored along with event order,
  per-location recent IDs and the ability to retry the same record ID.
  The ID lookup for batches of causes can be discarded. Queries must immediately
  see the restored history, even after direct edits to earlier records.
- `render_params` values must be JSON-compatible scalars, lists, or dicts with
  string keys. Store semantic values such as IDs or `null`, not translated
  surface strings, so records can render cleanly in another locale. If a record
  also stores compatibility display labels, it must keep the semantic IDs
  alongside them.
- `cause_event_ids` must be a list of canonical record IDs. It may be empty for
  root events, but non-empty cause IDs should point to existing
  `world.event_records` entries unless the payload is explicitly preserving a
  legacy dangling reference for diagnostics.
- Route visibility must cover both endpoints. Route block/reopen records store
  `from_location_id`, `to_location_id`, `endpoint_location_ids`, and matching
  `location:*` tags so reports and location queries can see the event from
  either connected site.
- Terrain-cell mutation records store semantic cell data, not rendered labels.
  Required `render_params` are `terrain_cell_id`, `x`, `y`, full old/new values
  for `biome`, `elevation`, `moisture`, and `temperature`, plus
  `changed_attributes`. The changed-attribute values must match the old/new
  differences regardless of list order, and sparse replay must reject stale
  records whose old values do not match the replayed cell. Optional params include `location_id`,
  `reason_key`, and `cause_event_id`. Impacts target `terrain_cell` with target
  ID `terrain:<x>:<y>` for each changed attribute. Location-linked mutations
  must also include a `location:<location_id>` tag.
- Compatibility `EventResult` projections may expose canonical `render_params`
  in metadata for legacy readers. Removed legacy metadata is not preserved.
- Migrating pre-current saves may lift legacy `history` and `world.event_log`
  entries into `world.event_records`. Already-migrated legacy records are
  skipped by canonical field identity so repeated migrations do not duplicate
  them.
- If both `language_evolution_history` and `language_runtime_states` are
  present, history wins. Runtime states are a convenience cache and must be
  rebuilt from history when history exists.
- If language history is absent, persisted runtime states may be loaded as the
  best available durable state.
- Bundle-backed topology rebuilds from active bundle seeds, then overlays
  serialized runtime state such as blocked routes when endpoints still match.
  Mismatched or duplicate route overlays must fail load rather than silently
  inventing topology. Unknown serialized route entries that do not target a
  canonical route pair are treated as stale legacy structure and ignored; they
  must never create routes in a bundle-backed world.
- Bundle-backed terrain snapshots are v8-compatible overlays. Load must first
  derive bundle topology, then validate that any serialized `terrain_map`
  snapshot is complete for that topology before applying it. Completeness means
  matching width/height, exactly one cell for every in-bounds coordinate, no
  duplicate coordinates, and no out-of-bounds cells. When no snapshot is present,
  load replays canonical `terrain_cell_mutated` records over the derived bundle
  terrain in canonical event order.
- Simulator-owned `world_changes_per_year` is a separate natural world-change
  generation budget for canonical PR-K slices such as route disruption,
  location-linked terrain mutation, natural era shift, civilization drift,
  natural rename, war open/end, and war-driven location-control shift. It must
  round-trip independently from `events_per_year` so ordinary character-event
  density remains comparable across saves. Natural generation should try other
  PR-K generators within the same budget slot when the initially selected
  generator cannot produce a valid change for the current world state.
- Bundle-backed unmodified terrain must stay compact. If the runtime
  `terrain_map` still matches the bundle-derived terrain, new saves omit
  `terrain_map`. If terrain differs but canonical `terrain_cell_mutated` records
  replay to the current terrain, new saves also omit `terrain_map`. Direct
  terrain edits, incompatible grids, malformed terrain records, or any current
  terrain state not reproducible from canonical records fall back to the full
  validated snapshot.
- Route block/reopen records may project endpoint pressure into ordinary saved
  `LocationState` fields and live traces. This does not add a route runtime
  save shape; the route blocked flag remains route state, and the local pressure
  is preserved through the existing location-state serialization contract.
- War declaration/end records may project local pressure into ordinary saved
  `LocationState` fields and live traces. The map derives active wars
  from declarations and treaties. The durable `world_arcs` entries track
  ongoing and resolved conflicts. On both load and save, check the participants,
  dates, phase, ownership and ordering of the linked declarations, battles
  and treaties. A setting can already be at war before the event log starts.
  Repeated declarations for the same active pair continue one process.
- Location rename records may project local attention pressure into ordinary
  saved `LocationState` fields and live traces. The canonical name and aliases
  remain the durable identity state; the projected attention pressure uses the
  existing location-state serialization contract.
- Era runtime projections are headless pre-persistence for the current PR-K
  guardrail. Canonical `era_shifted` and `civilization_phase_drifted` records
  may exist, and era/civilization pressure may be projected into saved
  `LocationState` fields, but world-level era runtime fields such as
  `world.era_key`, `world.civilization_phase`, `world.world_scores`, or
  `world.era_runtime` must not be treated as durable save fields until a later
  schema policy is documented. Era-shift commands change the era key; same-era
  phase movement is represented by civilization drift records. If stale
  era/civilization snapshot fields appear in a payload, `world.event_records`
  wins; when no canonical records exist, projections return unknown state
  rather than trusting the stale snapshot. See
  `docs/adr/0003-era-civilization-runtime-persistence.md`.
- Non-bundle serialized topology is explicit. It must validate site references,
  route endpoint references, duplicate route IDs, duplicate route pairs, and
  self-loops before hydration succeeds.
- For language and endonym details, keep this contract aligned with
  [`docs/language_engine.md`](language_engine.md).

## Optional campaign state in v9

- New campaign settings travel in the saved bundle. Loading an old world never opts
  it into age scaling, culture rules or new language triggers. Missing character
  `culture_key` and `care_adventure_id` remain absent. The latter links a living,
  injured patient to the rescue that treated them at this location.
- `Simulator.watch_target` is an optional bookmark. The selected actor or
  location must exist. A deceased actor remains a valid subject. Journey tracking
  uses committed actions in the history. Reading the board consumes no time.
- A missing `travel_days_per_cost` on an existing journey uses its original
  schedule. A delegated choice keeps the selected option and the explanation
  at decision time. A saved objective can name a sought resource, study word
  or recovery request. Validate the departure against the same participants
  and source before resuming.
- A repair authorization points to one closure and one end of the road.
  Receipts, the actual reopening and a later crossing are separate evidence.
  The history keeper also protects the first independent witness, live rescue
  evidence, dated readings and the event behind a recorded language change.
- Explicit endonyms in bundled worlds survive even when identical to the
  public name. Validate all names together before rebuilding lookups. Legacy
  migrations supply missing event IDs. A current event with no ID or a
  duplicate ID is invalid on input and output.
- If present, `active_seasonal_deltas` must be a list. Saving and loading
  both check that each entry binds to a live location and a seasonal
  attribute, with at most one entry per pair. Store the actual change after
  clamping as an integer between -100 and 100. A missing list in an older
  save means there is nothing to reverse.

## From a find to a witnessed crossing

Exploration, rescue, study, copy and repair commands recheck the exact offer.
Send the selected object back unchanged, including its numeric types. JSON
object key order can change. A boolean or a float cannot replace an integer.

1. `get_exploration_options` with `leader_id` returns `plans` and, when
   available, `closure_reports` keyed by search site. The latter describe
   current public records, with a date, route ID, closure event ID and the
   far end of the road. Send only the selected plan and the target to
   `start_exploration`. A report does not disclose the unclaimed text.
2. A same-day field survey in `get_inscription_studies.options` includes
   `departure_id` and `delay_days` of 1. Send the whole option as `option` to
   `study_inscription`. A finder needs the original, the recovery receipt,
   a leg just scheduled to leave the discovery site, time and supplies.
   The first return leg is replanned after a real simulation day. The
   source, the clue, a prior arrival when required, and the exact closure
   are recorded in the study. Reading a copy alone does not grant custody.
3. `get_inscription_studies.repairs` contains the carrier, source of funds,
   `survey_id`, forecast and `hazard_percent` for uninterrupted work and
   each work choice. Send the whole selected object as `offer` to
   `start_survey_repair`. The forecasts use current conditions. Acceptance
   reserves the silver in transit and does not advance the clock.
   The `cautious_work` object inside each offer describes the alternative
   if the carrier works carefully without a new decision on arrival. It
   includes `handling` (days on site), `hazard_percent`, `opening_day`,
   `completion_day` and `home_days` (waiting adventure ID to day or
   null if too late). Days count from dispatch, starting at one.
   To request it, pass `cautious_work: true` **alongside** the unchanged
   `offer` in `start_survey_repair`. Omitting the flag selects ordinary work.
   A later decision at the site can change the plan.
4. The optional `cargo.survey_id` links an authorized repair to the actual
   survey for this closure. A direct cargo order never acquires this
   credit retroactively. Reclosing the road invalidates the old authority.
   Only a surveyed repair can set `cargo.cautious_work` to true. The
   field is omitted for ordinary work, including older saves. When set,
   the instruction must agree with the departure record and the active
   work schedule, taking any later decision into account.
   Inspect `get_road_history.repairs` for the survey, work, reopening and
   first independent crossing. The crossing records the benefit on that
   segment. A new trip offered by `get_exploration_options.repair_outings`
   also requires a benefit over its entire outward route. Include the
   selected `reopening_id` alongside its plan and target when booking it.

5. `get_rescue_calls` returns injury reports in `calls`. Send one of the
   returned `plans` as `plan` to `start_rescue`. The day numbers include
   dispatch and assume uninterrupted travel, treatment and a return with the
   patient. A stop to decide or a change en route can move these dates.
   `possible_words` counts gaps in the leader's own readings that the patient
   could explain. No lesson is booked. `last_crossing_id` refers to a dated
   arrival here over a repaired road. An optional `road` describes the
   proposed outward journey. Its `outbound_days_saved` compares the entire
   trip to the same network without that repair. A null saving on a non-null
   road means there is no other way through. The plan is recomputed at
   dispatch and is not a new save field.

## Retrying a decision

A pending choice returned by `FantasyAppService.handle_command` includes
`adventure_id`, `choice_id` and `expected_revision`. Copy all three values
from a single observation. The same question can recur on another day.
The adventure revision identifies a particular choice. The simulator revision
also changes as days pass and expeditions start or advance. It does not
provide locking for concurrent writes or for unrelated world edits.

```python
from uuid import uuid4

pending = service.handle_command({"command": "get_pending_adventure_choices"})
if pending.data["choices"]:
    item = pending.data["choices"][0]
    request = {
        "command": "resolve_adventure_choice",
        "command_id": uuid4().hex,
        "adventure_id": item["adventure_id"],
        "choice_id": item["choice_id"],
        "expected_revision": item["expected_revision"],
        "option": item["default_option"],
    }
    answer = service.handle_command(request)
```

This selects the displayed default explicitly. To let the party decide, use
`delegate_choice` with the adventure ID and the two observation fields.
The short commands `resolve_choice` and `delegate_choice` still accept calls
without those two fields. They do not issue retry receipts.

- Use the exact fields shown. Each ID and the option must be a nonblank
  string of at most 128 characters. The revision must be a nonnegative integer.
- On success, `status` is `ok`. Keep the entire accepted request to retry.
  An identical retry returns the original `revision` and `data["record_ids"]`
  even after reload or removal of the completed adventure. A different
  request with a used ID conflicts. Use a new ID for each new answer.
- A `conflict` can also indicate stale observations. Read again before
  choosing. A `rejected` request has invalid input or no eligible target.
  Neither consumes the pending decision. Check `error` for the reason.
- An absent `AdventureRun.revision` means zero. A missing top-level
  `command_state` means revision zero and no receipts. At positive revision
  this object stores `revision` and `choice_receipts`. Each receipt has the
  request without `command`, its accepted revision and a single record ID.
  Saving and loading verify both directions of the receipt to event link.
  Retention protects the decision event. The receipt list grows with the
  number of distinct accepted retryable answers.

## Names in journey reports

`get_watch.journeys` and `advance_until_watch.changed_journeys` give the
stable `destination` ID, its `destination_now` and `destination_at_departure`.
The latter comes from the journey's own departure record and can be null.
An old name or alias by itself is not proof that a particular order used it.
Event summaries retain their historical names.

For a previously known call for help, `advance_until_watch.changed_calls`
contains the original `report_id`, the patient's `target_id` and `status` on the
day the player can send help again (`available`), loses the last option
(`blocked`), or can no longer act on that report (`closed`). A patient moving
away or a different party taking the job closes the old request. Neither
proves recovery. A pending decision pauses commands without invalidating the
request. This list is derived for the current advance and is empty if none
of those transitions occurred. The save carries no extra notification queue.

## Guardrails

- Add tests for every new serialized field that can conflict with an older
  adapter, cache, or derived projection.
- Prefer a single canonical durable record plus rebuildable projections.
- Do not add new top-level compatibility payload fields unless a migration
  needs them for old snapshots.
- Preserve backward-load compatibility when increasing `schema_version`.
