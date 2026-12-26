"""Check each actual save against a game that never restarts, then play both for another year."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path
from typing import Any

from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.i18n import use_locale
from fantasy_simulator.persistence.save_load import load_simulation_with_reason, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.testing.world_metrics import collect_world_health_metrics
from fantasy_simulator.world_history.retention import protected_event_ids


def state_digest(sim: Simulator) -> str:
    """Compare serialized state including numeric types, order within lists and both RNG streams."""
    payload = sim.to_dict()
    # Legacy substitution maps run in declaration order. Sorting those keys alone can hide a changed language.
    languages = payload["world"]["setting_bundle"]["world_definition"]["languages"]
    shifts = [list(language["sound_shifts"]) for language in languages]
    data = json.dumps((payload, shifts), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _measure(sim: Simulator, seed: int, years: int) -> dict[str, Any]:
    health = collect_world_health_metrics(sim.world)
    records = sim.world.event_records
    ids = {record.record_id for record in records}
    protected = protected_event_ids(sim.world)
    return {
        "seed": seed, "sim_seed": 1000 + seed, "years": years, "elapsed_days": sim.elapsed_days,
        "days_per_year": sim.world.days_per_year, "python": platform.python_version(),
        "records": len(records), "protected": len(protected), "missing_protected": sorted(protected - ids),
        "archived_causes": sum(bool(r.render_params.get("archived_cause_event_ids")) for r in records),
        "dangling_related": [r.record_id for r in records
                             if any(key not in ids for key in r.render_params.get("related_event_ids", []))],
        **{k: health[k] for k in (
            "danger_mean", "road_condition_mean", "alive", "dangling_cause_event_ids",
            "dangling_adventure_member_ids", "stranded_living_adventurers",
        )},
    }


def _compare(sim: Simulator, snapshot: Path, data: dict[str, Any]) -> None:
    data["original"] = state_digest(sim)
    if not save_simulation(sim, str(snapshot)):
        raise RuntimeError("Save failed")
    data.update(size=snapshot.stat().st_size, sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest())
    resumed, reason = load_simulation_with_reason(str(snapshot), restore_locale=False)
    if resumed is None:
        raise RuntimeError(f"Load failed ({reason})")
    data["restored"] = state_digest(resumed)
    for branch, key in ((sim, "direct_next"), (resumed, "resumed_next")):
        branch.advance_years(1)
        data[key] = state_digest(branch)


def checkpoint(sim: Simulator, seed: int, target: int, folder: Path) -> None:
    """Keep the input and per-checkpoint diagnostics even if validation fails."""
    folder.mkdir()
    data: dict[str, Any] = {"seed": seed, "years": target}
    try:
        remaining = target * sim.world.days_per_year - sim.elapsed_days
        if remaining < 0:
            raise ValueError("Checkpoint already passed")
        if remaining:
            sim.advance_days(remaining)
        data.update(_measure(sim, seed, target))
        _compare(sim, folder / "world.json", data)
    except Exception as exc:
        data["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        (folder / "result.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    if data["original"] != data["restored"] or data["direct_next"] != data["resumed_next"]:
        raise ValueError(f"Save or continuation diverged at {folder}")
    if any(data[k] for k in ("dangling_cause_event_ids", "missing_protected", "dangling_related",
                             "dangling_adventure_member_ids", "stranded_living_adventurers")):
        raise ValueError(f"Broken world references at {folder}")
    print(f"seed={seed} years={target} records={data['records']} bytes={data['size']} OK", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", nargs="+", type=int, default=[7, 11, 14, 17])
    parser.add_argument("--years", nargs="+", type=int, default=[150, 350, 420, 500])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.years[0] < 1 or args.years != sorted(set(args.years)):
        parser.error("Use positive, strictly increasing years")
    if len(set(args.seeds)) != len(args.seeds) or args.output.exists():
        parser.error("Use distinct seeds and a new output folder")
    args.output.mkdir(parents=True)
    with use_locale("ja"):
        for seed in args.seeds:
            sim = Simulator(campaign_world(12, seed), seed=1000 + seed, events_per_year=8,
                            adventure_steps_per_year=3, world_changes_per_year=1)
            for target in args.years:
                checkpoint(sim, seed, target, args.output / f"s{seed}-{target}")


if __name__ == "__main__":
    main()
