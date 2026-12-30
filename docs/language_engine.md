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
simulation; historical changes live in the language evolution ledger.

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

A static rule list acts on one sequence of segments. Separate events in the
history start from the previous surface form and segment it anew. Two adjacent
sounds can therefore become one digraph before the next event. Sound rule
IDs must be unique within a language's recorded changes. Keep the insertion
order of legacy `sound_shifts` maps, even when serializing saves for
comparison. Sorting those keys can change a loan's source stage.

- `evolve_surface_form(key, word)` takes an ancestral input. It runs each
  ancestor's founding stages with that ancestor's inventory, then the selected
  language's static and runtime rules. A parent's **later** innovations do
  not retroactively alter existing daughter languages.
- `evolve_stage(key, word, rules)` runs only the supplied rules, with the
  selected language's inventory. No naming-specific smoothing is applied.
- `evolve_segments(key, parts, rules)` processes the joined word and retains
  the original number of gloss slots. An unmodified digraph can straddle a
  boundary. A changed span belongs to its first input morpheme, and a deleted
  morpheme retains an empty slot.

An explicit split inherits exactly the parent's innovations up to that
position in the history, including earlier events in the same year. This
applies both to dictionary entries and to the evolution of name stems.
For authored daughters without an explicit split, the founding lexicon takes
the parent's static forms through only the daughter's rules. When the pool is full, space is reserved for the daughter's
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

## Tracing one word

```sh
python -m fantasy_simulator.content trace-sound-changes --language quenic --text dor
python -m fantasy_simulator.content trace-sound-changes --grey-pass --language khazic_valley --year 1110 --root gate
python -m fantasy_simulator.content trace-sound-changes --grey-pass --language khazic_valley --year 1110 --root toll_gate
```

Use `--text` to follow a hypothetical ancestral form through all applicable
stages. For example, `dor` passes through `ndor` to become `nor`. Use `--root`
to start at the actual introduction of a dictionary entry. The older gate
changes from `bar` through `par` to `pal`. The toll gate enters the language
as `war` in 1110, after the change to final r. Trying `--text war` gives
`wal` because it assumes the form was present for that change.

When `--root` starts with a loan, `borrowing` shows the previous local
form, the donor's form at that moment, the default segment substitutions
and the form actually recorded. For the toll gate the donor has `var`,
the automatic mapping gives `mar`, and the author chose `war`. The trace
continues from `war`. Each lookup stops just before the borrowing event,
even if a second change occurred later that year.

Each step reports the input and output segments and zero-based positions
in **that step's input**. A rule can have both matched and blocked sites.
A blocked site records the first failed condition. An identity rule can
match without changing the surface. The trace uses the same matcher as
normal generation. Neither a preview nor a trace advances the world.

For a campaign, use the setting bundle file as the positional argument and
pass the array of evolution records via `--history` in place of `--grey-pass`.
For example, run the following from the directory containing both files.

```sh
python -m fantasy_simulator.content trace-sound-changes campaign.json --history history.json --language quenic --root road
```

Preserve the key order in legacy `sound_shifts` objects. Sorting those keys can
reorder laws, invalidate stage IDs and break references to donor forms.
Use the ordered `sound_change_rules` array for new content. All records
are validated before showing a prefix with `--year`. Before a split,
a preview omits the daughter language and an explicit request for it fails.

## Giving a word a history in play

The Aethoria bundle includes one rule in `world_definition.language_innovations`.
A shipment that repairs a closed road can teach the delivery site the other
end's word for “road”. The result appears in the mission details. A shared
language or an unchanged adapted form leaves the vocabulary intact.

Standard new campaigns add five rules in `content/aethoria_customs.py`,
plus the roots for “remedy” and an instrumental adposition. A tablet can
now say what someone used to treat a patient. The instrument follows
the language's own adposition order. The campaign saves these definitions.
Loading a world or constructing a bare `World()` does not inject them.

| Event | Change | Minimum years since the language last changed this way |
|---|---|---:|
| Paid road repair | Borrow “road” at the destination | 25 |
| Ordinary reopening | Aethic Common can borrow “salt” | 75 |
| Treatment | Borrow “remedy” from the carrier's departure site | 25 |
| Two arrivals | Borrow the travellers' word for “traveller” | 25 |
| Closure | Bind the local plural particle | 100 |
| Change of era | Aethic Common forms “market” from “merchant” and “hall” | 100 |

The road rules share an interval in each receiving language. The two
spoken loans each have their own interval. An eligible event still needs
a different result. Adopting another language's word order requires an explicit rule
in the setting. The following example contains only the repair rule.

```json
[
  {
    "trigger": "road_repaired",
    "kind": "borrowing",
    "min_interval_years": 25,
    "payload": {"root_key": "road"}
  }
]
```

The bundle can also describe the following changes. Each rule requires a
positive interval and may select a single authored `language_key`.

| Kind | Example payload | Effect |
| --- | --- | --- |
| `borrowing` | `{"root_key":"road"}` | Copy the donor's dated word for this meaning through recipient sound adaptation. |
| `lexical` | `{"root_key":"bridge","modifier":"stone","head":"road"}` | Coin a compound in the local language. |
| `morphology` | `{"morpheme_key":"PL"}` | Bind an existing particle on its original side using its present pronunciation. |
| `syntax` | `{"parameter":"clause_order"}` | Adopt a differing parameter from the donor. |

For contact by road, borrowing and syntax require a recorded
`route_reopened` event with distinct authored endpoint languages. The recipient is the first endpoint on ordinary
reopening and the delivery site when an authorized repair caused the reopening.
The more specific `road_repaired` rule overrides a general reopening rule.
Within each trigger, a language-specific rule wins. Other kinds can also react
to `route_blocked`, `location_renamed`, `location_faction_changed`, `era_shifted`,
`civilization_phase_drifted`, `war_declared`, `war_ended` and `war_battle`.
Compound outputs cannot serve as inputs to another rule.

Where a sound change is scheduled, the event tries it first. The four kinds
of innovation then run in table order so a compound can include a borrowed
form. Only an actual change starts the corresponding interval.
Non-sound changes do not affect the seed or interval for annual sound changes.
The reopening ID links the loan back to the repair and the original work order.
When the donor later replaces its word for road, the inscription screen can
show where that older word survives. It checks the original introduction of
the word and the borrowing event. A new entry with the same spelling does
not qualify.

### A word spoken, inscribed and taught again

The people involved leave evidence at the time of contact. A later
reader can use that evidence even after the speakers die.

- `adventure_medicine_given` requires a receipt for the consumed dose. The
  carrier needs proficiency 35 in the language of the origin and the patient
  needs 35 in the destination language. The two sites record treatment in
  their own words before the recipient tries the loan. A late arrival has
  its own account and cannot introduce the word.
- `migrant_speech` requires a speaker with proficiency 75 or higher.
  The scribe can place a quotation such as `‹ne›` beside the local
  `rewuh`. Two distinct visitors in different years, at most 150 years
  apart, must bring the same donor entry to the same host culture and
  language. A sound change preserves the entry. An unrelated homophone
  cannot supply the earlier example. The second tablet still uses the
  previous term. A successful loan can affect the next one.
- A published translation can supply a noun to a local teacher with
  proficiency 35. Choose either the scribe's term or the visitor's
  quotation when available. The donor cursor points to the original
  tablet. The recipient adapts that old form using its current sound
  system. Each lesson takes a day, leaves a tablet and starts a 25-year
  interval per receiving town, language and noun in regional campaigns. It leaves road and speech
  intervals alone.

From a published lesson, follow later uses through sound changes and
further loans. Following a link still requires excavating the exact
tablet and studying it to see its translation. The archive records which
published comparison or sequence of transfers helped a reader. See the
[worked example in Japanese](chronicles.md#古代の旅人が自分をどう呼んだか).

### How a settlement keeps its own vocabulary

New Aethoria campaigns opt into `regional_annals`. Existing worlds
without this flag keep the shared archive and language-wide lessons.
The regional vocabulary covers salt borrowed on a road reopening,
the traveller noun learned from migration, and nouns taught by a player.
A community starts using the entry locally. A speaker with at least 35
proficiency can carry it between towns that speak the same language
on a completed journey. Each transfer records the road and the previous
attestation. Earlier tablets preserve the local vocabulary at their
date, including regular changes to the sounds of older words.

The first eligible merchant journey each year from each origin leaves
a pair of market records. Smithies export iron, mills export bread and
ordinary markets export salt. The two loads exercise the plural,
accusative and genitive in actual clauses. The recipient records the
delivery before adopting any vocabulary carried on that same journey.
The load is a scribal convention and has no effect on inventories.

### From a dialect to a recovered voice

Two qualifying visitors reaching the same settlement 50 to 150 years
apart can found a dialect. All direct routes to other parent-language
settlements must have been closed for at least 50 years, or there must
be no such route. The second visitor's tablet precedes the split. The
child inherits the parent's history up to that point. It may borrow
clause order or adposition placement from the donor. Its future sound
changes and vocabulary have their own history.

Adults can practise one dialect each year with a speaker present at
the same site. Beginners need a shared language and a local, personal
or prior language connection. Partners are selected from the same
pre-birthday snapshot. A learner gains five points up to 90. The
ledger names the partner at 35 and 75. Children have separate rules
for learning from parents and local speakers.

A surviving participant in a wedding, rescue or treatment can identify
an unknown verb in a commissioned study if the two people and place
remain distinguishable. The archived study still has to justify the
syntax and other words. A learner at proficiency 1–34 can read a
published verb aloud once per dialect and verb, gaining up to five
points with a ceiling of 35. The local scribe records the old verb as
a quotation. The source page links the recitals to subsequent recorded
conversations. See the [wedding and its readers](chronicles.md#婚礼の言葉を町に取り戻す).

### Who can use a translation

Readers share the rubbing they are studying. Other evidence comes
from their own work, copies held in town and, for commissioned work,
completed player projects. A traveller can take a missing edition to
the next town. A player can also dispatch a copyist. Copying happens
on arrival and deposit happens on the return home. A study citing a
copy keeps the publication and delivery IDs, so later discoveries
cannot retroactively supply evidence for an earlier reading.

### Reading a call for help

A stranded leader can leave two clauses in their strongest known language
(proficiency 35 or more) when one road leads home and another goes elsewhere.
The speaker waits at the homeward entrance. One clause names that entrance and
the other rules out the alternative. Clause order and the list of signs are independent.
The genitive on the place name stays inside the locative phrase. Both names
use the endonyms on the day of injury. The report preserves the corresponding
map labels and the exact cursor in the language history.

The rescue list always gives a person and a settlement. The leader can read
the details at proficiency 35. A free, healthy adult at the departure site
can also translate with 35 in that language and in one shared with the leader.
Without a reader the player can compare the signs and guess. The ordinary
rescue option remains available. A first choice saves or costs one third of
the rescue interval rounded down, up to two days. It changes the search at
the reported site. Travel, treatment requirements and risks still apply.

The dispatch and rescue cite the initial report. After publication, compare
the clauses with the tablet. A sound change appears when exactly one recorded
sound change connects the two attested locatives in the same language.
Where a reopening is the cause, identify its endpoints on the witness's map.
The [Japanese example](chronicles.md#イヴォはどちらの入口にいるか) traces this
through a translation three centuries later.

A published page also links to the exact texts the researcher cited and to
later studies that used this work. Look at each step, since a reader may
cite their own earlier notes in the final translation. Show the first
citation for each pair in each direction. Both tablets must have public
translations. A single word identified on an untranslated rubbing can
still help someone else read without revealing the rest of the text.

### Reading portable inscriptions

An inscription preserves the original text and a history cursor, including
within the same year. For the same stage, direct proficiency of 35 unlocks
root glosses and 75 unlocks the translation. With an older stage, compare
each original word with its counterpart today. Use the same language from
proficiency 35 and other languages from 50. A word counts if proficiency
times one minus the distance rounds to at least 35. A remembered word also
counts for this particular inscription. Show only recognized roots. Indirect
understanding is capped at 60. Full translation still requires direct
proficiency of 75, all roots, and matching order and grammatical markers.
A previous translator can recognize that exact original after a grammatical
change if their direct proficiency is still at least 75. Others cannot inherit
a complete translation by collecting isolated words. The study view compares
the dated sentence with its current wording and shows the last three changes
that altered its surface or construction. The service returns the full list and cause IDs.
Display labels are independent of the text. Older stage fingerprints are
accepted on replay.

An on-site note keeps the text, analysis, reader, place name, date and evidence
of custody. Today's comparison is a separate projection. At a fresh closure,
the word for road is enough to look for a route. The clues for old or close
need that same reader's earlier arrival at the site. A survey takes a day.
A child or apprentice at the same site can learn one visible word. Another
reader can visit the copy in person, including after the writer dies. A travelling student learns on
arrival. The writer's child can additionally request custody of a lost original
with a matching record of loss. A visit without that request leaves custody
alone. A child who already knows every word can return for the original.

Even a custodian who never wrote a note can leave a source for a later reader.
An estate needs a recorded transfer to the deceased and a dated death with a
site. For a fatal duel the victim is the loser. Send a reader to the site or
spend a day there in person. A candidate list shows how much the reader might
understand. An actual note depends on the original still being there and on
what the reader recognizes at arrival. Neither custody nor ownership changes.
The new note can be visited and its words learned like other field notes.
Only one estate note per reader and custody record is allowed. The author can
die later without invalidating an earlier note. A recorded death rules out
subsequent participation in a study, lesson or reading trip.

## Registering a daughter language during a campaign

This option adds a named language to the setting. It leaves settlement
languages and individual proficiencies intact. A settlement adopts its
own daughter through the contact and isolation rules above.

Take a normal simulation save and create a **new** save at the same in-world
date. This command refuses to overwrite the original or an existing output:

```sh
python -m fantasy_simulator.content split-language campaign.json river.json --parent quenic --language river_quenic --name "River Quenic" --interval 5
python -m fantasy_simulator.content inspect-language river.json --language river_quenic --root gate --marker ACC
```

Load `river.json` into the normal game and continue. To inspect an earlier
attestation, pass `--year YEAR`; `--cursor N` additionally limits the view to
the first `N` history records so two events in the same year can be compared.
A daughter does not exist before its own registration. Use the same input
with the parent key to compare their forms. The inspection returns JSON, with
the ancestry, stage ID, current word order, and optional word and gloss.
`--interval` counts from registration, defaults to the parent's interval,
and can be set to zero to disable automatic annual drift.

In Python the same operation is
`fantasy_simulator.world_language.branches.register_daughter_language(world, parent_key=..., language_key=..., display_name=...)`.
It writes one `kind: "split"` record with the new key, parent key, display
name and evolution interval. The existing v9 history field preserves its
position; the authored `SettingBundle` is unchanged. The semantic generator
replays the parent's attested vocabulary, morphology, syntax, loans and
sound history up to, but not including, that record. It derives inherited
inflected forms through the historical rules, not by adding an ending to
the already changed modern lemma. Legacy naming separately inherits the
parent's split-time pools and rules. The daughter and its own daughters
subsequently evolve with their own RNG and runtime states.

- Registration creates a language, not a population, trade route, location,
  or automatic speaker assignment. No existing place is renamed by it.
- Save/load reconstructs the roster from history, even if the name/runtime
  cache is missing. Old v9 saves keep their original behavior. A legacy
  cache-only save with changes but no dates remains playable, but cannot
  be newly forked until a history is available; no dates are invented.
- A metadata-only setting update is allowed. Once runtime daughters exist,
  replacing their founding language definitions or authored root data is
  refused rather than silently deleting/rebasing the living branches.
- A save with runtime registration requires a build that recognizes it.
  Static/authoring-only split records still use their original format.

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
