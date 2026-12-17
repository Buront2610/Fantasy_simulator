# Language Engine Authoring Notes

`fantasy_simulator.language` is the procedural language package for generated
names, historical sound change, and world-facing endonyms.

## Responsibility Split

- `fantasy_simulator/language/schema.py`
  - Structured sound-change rule DTOs and validation constants.
- `fantasy_simulator/language/phonology.py`
  - Tokenization, feature-class matching, and ordered sound-change application.
- `fantasy_simulator/language/state.py`
  - Runtime-only evolution records and mutable language state.
- `fantasy_simulator/language/presets.py`
  - Historically inspired rule pools keyed by `inspiration_tags`.
- `fantasy_simulator/language/laws.py`
  - Cause-aware linguistic laws used when world events trigger immediate
    language evolution.
- `fantasy_simulator/language/engine.py`
  - The main authoring/debug surface for lexicon generation, naming pools,
    toponym generation, productive-rule selection, and runtime evolution.

`World` owns only the active runtime state and delegates language work through
`world_language/`. Static bundle data must remain immutable during
simulation; all historical drift lives in `LanguageRuntimeState`.

## Static Vs Runtime

- `LanguageDefinition`
  - Authored once in the `SettingBundle`.
  - Contains the base inventory, author-defined rules, optional feature
    subsets, and `inspiration_tags`.
- `LanguageRuntimeState`
  - Created and mutated by simulation.
  - Stores applied runtime rules plus derived naming/toponym material.
- `LanguageEvolutionRecord`
  - The durable history log used for replay and migration compatibility.

Persistence contract:

- `language_evolution_history` is the canonical durable record.
- `language_runtime_states` is a derived cache stored for convenience.
- When history exists, load rebuilds runtime state from that history so the
  "runtime-state present" and "history replay" restore paths remain
  semantically equivalent.
- If history is absent, persisted runtime state is used as-is.
- If neither exists, the bundle's static language definition is the complete
  source of truth.
- Cross-area serialization precedence is summarized in
  [`serialization_contract.md`](serialization_contract.md).

## Rule Order

Rule application is ordered and deterministic.

Effective surface-form evaluation uses:

1. legacy `sound_shifts`
2. authored `sound_change_rules`
3. runtime-applied rules from `LanguageRuntimeState`

Each historical rule runs **once**, in order, across all non-overlapping
matches in its input. For example, with `k → t` then `p → k`, `pa` becomes
`ka`, never `ta`. Rules never feed themselves or an earlier rule.

- `evolve_surface_form(key, word)` takes an ancestral input. It runs each
  ancestor's static stages with that ancestor's inventory, then the selected
  language's static and runtime rules. A parent's **later** innovations do
  not retroactively alter existing daughter languages.
- `evolve_stage(key, word, rules)` runs only the supplied rules, with the
  selected language's inventory. No naming-specific smoothing is applied.
- `evolve_segments(key, parts, rules)` processes the joined word and retains
  the original number of gloss slots. An unmodified digraph can straddle a
  boundary. A changed span belongs to its first input morpheme, and a deleted
  morpheme retains an empty slot.

The founding lexicon takes the parent's static forms through only the
daughter's rules. When the pool is full, space is reserved for the daughter's
own distinct seed forms while retaining parent-first order. A shared form
takes one slot in this legacy naming pool, not two. This is separate from
identifying words by meaning.

Evolution rule selection is separate from surface evaluation:

1. cause-aware linguistic laws when a world event supplies a `cause_key`
2. inherited `evolution_rule_pool`
3. local `evolution_rule_pool`
4. preset rules from `inspiration_tags`
5. fallback drift if no productive authored/preset rule changes any sampled form

Productivity is tested on at most 32 existing forms; no new full profile
is built just to evaluate a candidate. The generic fallback only merges
phonemes already in that language's inventory. Generated event laws do
not repeat the same source, target, position and contexts just because the
event ID changed. Explicitly ordered authored rules still run as specified.

Control changes and reopened routes count as contact. Blockades and natural
environment shifts count as isolation. Era changes and official renamings
can trigger prestige shifts. The selected law is stored as a normal
`LanguageEvolutionRecord`, so `rule_key`, `rule_description`, `cause_key`, and
`cause_event_id` remain visible through history replay and `world.language_status()`.

## Feature-Based Phonology

Context descriptors such as `front_vowel`, `back_vowel`, `liquid`, and
`fricative` are matched against feature classes, not raw string heuristics at
call sites.

Only declared or inherited phonemes define the tokenizer. Unknown symbols
are read one character at a time. The source and target of a rule are
sequences in the same inventory: adding a rule on `dor` does not make it
one vowel or hide the `nd` in `ndor`. Individual new segments in a rule can
supply context features without altering how earlier text is segmented.
Hints test whole phones (`th` is not a stop because it starts with `t`).
A nonempty authored class replaces the inferred class. When the base
inventory is inherited, its parent's authored subsets are also inherited
unless overridden.

## Cache and replay checks

Default classes are immutable and shared by inventory. Stage caches are
keyed by language and the exact ordered rule tuple, not just its length:
alternative histories with the same number of rules cannot collide. Each
language retains at most 32 stage pipelines, each with up to 512 evaluated
forms. Runtime changes invalidate profile and toponym caches in the affected
branch only. Founding forms and unchanged rule signatures can be reused.

Run `python -m playtest_scripts._playtest_language --seed 17 --years 300`
to compare language-evolution CPU time against total simulation CPU time.
The event fingerprint covers year, month, day, kind and location in order,
before old years are pruned. It intentionally excludes UUIDs, rendered
text and names whose spellings are expected to change.

## `inspiration_tags`

`inspiration_tags` opt a language into rule presets from
`fantasy_simulator/language/presets.py`.

These tags are:

- inspiration only, not claims of linguistic accuracy
- additive to the language's own `evolution_rule_pool`
- deterministic once selected into the bundle

Current tags include Romance-, Celtic-, Germanic-, and Turkic-like rule pools.
They should be used to push a language toward a recognizable developmental
flavor, not to mirror a real language one-to-one.

## Endonyms And System Aliases

There are two related but different concepts:

- `location_endonym(location_id)`
  - The current site-native name, including the attested form in an older save.
    A fixed authored `native_name` is exempt from sound changes.
- `LocationState.aliases`
  - The visible alias list persisted on the location.

Contract:

- Generated endonyms are stored separately on `LocationState.generated_endonym`.
- A new sound change operates on that stored form. Adding a candidate
  stem or suffix does not redraw existing names. Only an actual surface
  change adds history, using that innovation's year and cause.
- World-memory aliases remain in `LocationState.aliases`.
- Save/load must be able to regenerate missing generated endonyms from runtime
  state or history replay without consuming alias capacity.
- When a bundle update rebases the language tree, stale generated endonyms from
  the previous language state should be dropped and replaced by the current one.
- User-added aliases should continue to survive normal structural rebuilds.

If debugging alias behavior, compare:

- `world.location_endonym(location_id)`
- `world.get_location_by_id(location_id).generated_endonym`
- `world.get_location_by_id(location_id).aliases`
- `world.language_status()`
- serialized `language_runtime_states`
- serialized `language_evolution_history`

`world.language_status()` is a summary/debug surface, not a lossless snapshot.
It intentionally shows recent evolution records and short sample prefixes. For
full forensic comparison, pair it with serialized runtime state and history.

## Debugging Checklist

Current `resolve_language()` fallback contract:

1. exact selector match
2. partial best match among the selectors that were provided
3. highest-priority `is_lingua_franca`
4. if exactly one language exists, use that
5. otherwise return `None`

Higher-level callers such as `CharacterCreator` may still apply a legacy
`naming_rules` fallback after language resolution fails.

- Surface form changed unexpectedly:
  - Inspect `LanguageEngine.effective_sound_shift_map()`
  - Inspect authored rule order and runtime-applied rules
  - Verify declared inventory, feature subsets and the tokenized rule sequence
- Evolution did not happen:
  - Check `evolution_interval_years`
  - Check `language_origin_year`
  - Confirm the candidate rule is productive on sampled forms
- Save/load mismatch:
  - Compare a runtime-state save with a history-replay-only save
  - If both are present, treat `language_evolution_history` as the source of truth
  - Confirm saved endonyms survive hydration without additional rename records
  - Confirm `language_evolution_history` and `language_runtime_states` tell the
    same story
