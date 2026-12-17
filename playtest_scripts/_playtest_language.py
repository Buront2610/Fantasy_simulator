"""Compare the same CLI world across revisions: python -m playtest_scripts._playtest_language."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
from time import perf_counter, process_time
from unittest.mock import patch

from fantasy_simulator.i18n import set_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.world_language import facade


def run(seed: int = 17, years: int = 300) -> None:
    """Report language-evolution CPU time and an incremental event-order fingerprint.

    UUIDs and rendered text are intentionally excluded. Keep each year's events
    before retention can prune them, not only the final retained suffix.
    """
    set_locale("ja")
    world = _build_default_world(num_characters=12, seed=seed)
    sim = Simulator(world, events_per_year=8, adventure_steps_per_year=3, world_changes_per_year=1, seed=seed + 1000)
    language_cpu = 0.0
    digest = hashlib.sha256()
    total = 0

    def measure(function):
        def timed(*args, **kwargs):
            nonlocal language_cpu
            start = process_time()
            result = function(*args, **kwargs)
            language_cpu += process_time() - start
            return result
        return timed

    with ExitStack() as stack:
        for name in ("apply_language_evolution_from_event", "maybe_evolve_languages_for_year"):
            stack.enter_context(patch.object(facade, name, measure(getattr(facade, name))))
        cpu_start, wall_start = process_time(), perf_counter()
        for elapsed in range(1, years + 1):
            year = world.year
            sim.advance_years(1)
            events = [
                (item.year, item.month, item.day, item.kind, item.location_id)
                for item in world.event_records if item.year == year
            ]
            digest.update(json.dumps(events).encode("utf-8"))
            total += len(events)
            if elapsed in {1, 20, 120, 200, years}:
                cpu = process_time() - cpu_start
                print(json.dumps({
                    "seed": seed, "years": elapsed,
                    "wall_s": round(perf_counter() - wall_start, 4),
                    "cpu_s": round(cpu, 4), "language_cpu_s": round(language_cpu, 4),
                    "language_cpu_pct": round(100 * language_cpu / cpu, 2),
                    "language_changes": len(world.language_evolution_history),
                    "fallback_count": sum(r.rule_key.startswith("fallback:") for r in world.language_evolution_history),
                    "longest_endonym": max(len(site.generated_endonym) for site in world.grid.values()),
                    "events": total, "event_order_sha256": digest.hexdigest(),
                }), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--years", type=int, default=300)
    args = parser.parse_args()
    run(args.seed, args.years)
