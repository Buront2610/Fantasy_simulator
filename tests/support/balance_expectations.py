"""Health-band expectations for simulation balance smoke tests."""

WORLD_HEALTH_SEEDS = (7, 42)
WORLD_HEALTH_YEARS = 30
WORLD_HEALTH_STARTING_POPULATION = 20

# These are not "perfect balance" claims. They are executable tripwires for the
# review_report_2026-06-10 findings: extinction, marriage starvation, and
# tragedy-free adventures should not silently return. Combat bands catch the
# §12 regression where battles fall back to single-roll, flavor-only logs.
MIN_ALIVE_AFTER_HEALTH_RUN = 10
MIN_TOTAL_MARRIAGES = 1
MIN_TOTAL_IMMIGRATIONS = 1
MIN_TOTAL_ADVENTURE_RISK_OUTCOMES = 3
MIN_TOTAL_COMBAT_EVENTS = 10
MIN_TOTAL_COMBAT_ROUNDS = 30
MIN_TOTAL_MAGIC_COMBAT_ACTIONS = 1

# Save-footprint guard for the 30y/20-character world-health smoke. This is a
# tripwire, not a compression target: the review measured multi-MB growth over
# much longer runs, so this band only catches sudden runaway history growth.
# Finite asset inventories and their canonical provenance add ~20 KB at seed42/30 years.
# Keep gameplay bands unchanged; reserve 30 KB for this persistent, non-duplicated state.
MAX_WORLD_HEALTH_SAVE_JSON_BYTES = 1_530_000
MAX_WORLD_HEALTH_EVENT_RECORDS = 1_500

# Aethoria starts near danger 48 and roads 46. Allow large local shocks, not
# the old convergence to danger 96 / roads 0 or the collapse of regional contrast.
MAX_LOCATION_MEAN_ABS_DRIFT = 25
MIN_DANGER_SPAN = 20
MIN_ROAD_CONDITION_MEAN = 25
