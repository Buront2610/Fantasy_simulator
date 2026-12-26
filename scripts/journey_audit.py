"""Measure time spent away, opportunities to decide, and the costs of adventuring.

Run with python -m scripts.journey_audit --seeds 7 14 17 --years 20 --output audit.json
Participation is counted at each event. Locations and health are sampled at the end of each day.
Use --legacy-ages for Aethoria without species-specific age scaling and eligibility.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
from typing import Any

from fantasy_simulator.app.campaign import REFERENCE_LIFESPAN, campaign_world
from fantasy_simulator.app.exploration import exploration_leaders
from fantasy_simulator.character import Character
from fantasy_simulator.i18n import set_locale
from fantasy_simulator.simulation import Simulator
from scripts.lifecycle_audit import LifecycleObserver


def family_days(living: dict[str, Character]) -> tuple[int, int]:
    """Count each living person once, even if multiple co-located relatives qualify."""
    eligible: set[str] = set()
    together: set[str] = set()
    for key, actor in living.items():
        relatives = {ref for ref, tags in actor.relation_tags.items() if "child" in tags or "parent" in tags}
        if actor.spouse_id:
            relatives.add(actor.spouse_id)
        for ref in relatives:
            other = living.get(ref)
            if other is None or ref == key:
                continue
            eligible.update((key, ref))
            if (actor.location_id and actor.location_id == other.location_id
                    and not actor.active_adventure_id and not other.active_adventure_id):
                together.update((key, ref))
    return len(eligible), len(together)


class JourneyObserver(LifecycleObserver):
    def __init__(self, seed: int, *, legacy_ages: bool = False) -> None:
        reference = None if legacy_ages else REFERENCE_LIFESPAN
        super().__init__(campaign_world(12, seed, reference=reference), seed=1000 + seed)
        self.totals: Counter[str] = Counter()
        self.totals["can_start"] = int(bool(exploration_leaders(self)))
        self.concurrency: Counter[int] = Counter()

    def _run_day(self, month: int, day: int) -> None:
        super()._run_day(month, day)
        living = {a.char_id: a for a in self.world.characters if a.alive}
        eligible, together = family_days(living)
        self.totals["family_eligible_days"] += eligible
        self.totals["family_together_days"] += together
        self.totals["living_days"] += len(living)
        self.totals["away_days"] += sum(bool(a.active_adventure_id) for a in living.values())
        self.totals["injury_days"] += sum(a.injury_status != "none" for a in living.values())
        self.totals["critical_days"] += sum(a.injury_status in ("serious", "dying") for a in living.values())
        self.concurrency[len(self.world.active_adventures)] += 1

    def _commit_adventure_start(self, run: Any, members: list[Character], *, requested: bool = False) -> None:
        super()._commit_adventure_start(run, members, requested=requested)
        self.totals["starts"] += 1
        if run.objective and run.objective.purpose == "rescue":
            self.totals["rescue_starts"] += 1

    def _complete_resolved_adventure(self, run: Any) -> None:
        super()._complete_resolved_adventure(run)
        self.totals["ends"] += 1
        self.totals["ended_" + str(run.outcome)] += 1


def _first_pause(sim: JourneyObserver, years: int) -> dict[str, Any] | None:
    """Pause at the first decision. Resume the very same year as in chronicle mode."""
    first = None
    for _ in range(years):
        remaining = sim.world.days_per_year
        if first is None:
            remaining -= sim.advance_until_decision(remaining)
            pending = sim.get_pending_adventure_choices()
            if pending:
                item = pending[0]
                first = {
                    "day": sim.elapsed_days, "adventure": item["adventure_id"], "options": item["options"],
                    "deadline": item.get("days_until_deadline"), "reason": item.get("default_reason_key"),
                    "estimated": sorted(item.get("option_estimates", {})) == sorted(item["options"]),
                }
        if remaining:
            sim.advance_days(remaining)
    return first


def measure(seed: int, years: int, *, legacy_ages: bool = False) -> dict[str, Any]:
    sim = JourneyObserver(seed, legacy_ages=legacy_ages)
    first = _first_pause(sim, years)
    totals = sim.totals
    totals.update({"below_maturity_" + kind: count for kind, count in sim.immature.items()})
    totals["births"] = sim.counts["birth"] // 2
    totals["immigrants"] = len(sim.world.characters) - 12 - totals["births"]
    for count, days in sim.concurrency.items():
        totals["expedition_days"] += count * days
        if count > 1:
            totals["overlap_days"] += days
    totals["days"] = sim.elapsed_days
    totals["deaths"] = sum(not actor.alive for actor in sim.world.characters)
    for receipt in sim.world.assets.operations.values():
        owner = receipt.get("new_owner") or {}
        if owner.get("kind") != "character":
            continue
        if receipt["kind"] == "stock_transfer" and receipt["owner"] != owner:
            totals["stock_acquired"] += receipt["quantity"]
        if receipt["kind"] == "artifact_move" and receipt["reason"] in ("discovered", "recovered"):
            totals["artifacts_" + receipt["reason"]] += 1
    persisted = sim.to_dict()
    return {
        "seed": seed, "years": years, "legacy_ages": legacy_ages,
        "totals": dict(totals), "concurrency": dict(sim.concurrency),
        "first": first, "roundtrip": persisted == Simulator.from_dict(persisted).to_dict(),
    }


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    totals: Counter[str] = Counter()
    for row in rows:
        totals.update(row["totals"])
    pauses = [row["first"] for row in rows if row["first"]]
    return {
        "worlds": len(rows), "decisions": len(pauses),
        "median_first_day": median(item["day"] for item in pauses) if pauses else None,
        "with_deadline": sum(item["deadline"] is not None for item in pauses),
        "with_estimates": sum(item["estimated"] for item in pauses),
        "with_reason": sum(bool(item["reason"]) for item in pauses),
        "roundtrips": sum(row["roundtrip"] for row in rows), "totals": dict(sorted(totals.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=[7, 11, 14, 17])
    parser.add_argument("--years", type=int, default=20)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--legacy-ages", action="store_true")
    args = parser.parse_args()
    if args.years < 1 or len(set(args.seeds)) != len(args.seeds):
        parser.error("Provide a positive duration and distinct seeds")
    if args.output and args.output.exists():
        parser.error("Use a new output file")
    set_locale("ja")
    rows = [measure(seed, args.years, legacy_ages=args.legacy_ages) for seed in args.seeds]
    summary = aggregate(rows)
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            json.dump({"summary": summary, "runs": rows}, file, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    violations = any(k.startswith("below_maturity_") and n for k, n in summary["totals"].items())
    if summary["roundtrips"] != len(rows) or (violations and not args.legacy_ages):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
