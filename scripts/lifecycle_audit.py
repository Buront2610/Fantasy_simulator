"""Run seeded Aethoria worlds with or without the optional lifecycle reference.

Usage: python -m scripts.lifecycle_audit --seeds 7 14 42 --years 30
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from fantasy_simulator.character import Character
from fantasy_simulator.character_creator import CharacterCreator
from fantasy_simulator.character_model.life_stages import life_stages
from fantasy_simulator.events.lifecycle import natural_death_chance, resolve_aging_event
from fantasy_simulator.i18n import set_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.testing.world_metrics import collect_world_health_metrics
from fantasy_simulator.world import World


class _Observer(Simulator):
    """Count at commit, before history retention can discard any old evidence."""

    def __init__(self, world: World, seed: int):
        super().__init__(world, seed=seed, events_per_year=8, adventure_steps_per_year=3, world_changes_per_year=1)
        self.counts: Counter[str] = Counter()
        self.under_twelve: Counter[str] = Counter()
        self.immature: Counter[str] = Counter()

    def _note(self, kind: str, actor: Character) -> None:
        self.counts[kind] += 1
        if actor.age < 12:
            self.under_twelve[kind] += 1
        if not life_stages(actor, self.world).mature(actor.age):
            self.immature[kind] += 1

    def _commit_adventure_start(self, run, members, *, requested=False):
        super()._commit_adventure_start(run, members, requested=requested)
        for member in members:
            self._note("leader" if member.char_id == run.character_id else "companion", member)

    def _record_event(self, result, location_id=None):
        record = super()._record_event(result, location_id)
        if result.event_type in ("battle", "battle_fatal", "marriage", "romance", "birth"):
            participants = result.affected_characters
            if result.event_type == "birth":
                participants = participants[1:]
            for actor_id in participants:
                self._note(result.event_type, self.world.get_character_by_id(actor_id))
        return record


def _build(seed: int, reference: int | None) -> _Observer:
    world = World()
    if reference is not None:
        bundle = world.setting_bundle
        bundle.world_definition.lifecycle_reference_lifespan_years = reference
        world.apply_setting_bundle(bundle)
    rng = random.Random(seed)
    creator = CharacterCreator(world.setting_bundle)
    places = [loc.id for loc in world.grid.values() if loc.region_type != "dungeon"]
    for _ in range(20):
        actor = creator.create_random(rng=rng)
        actor.location_id = rng.choice(places)
        world.add_character(actor, rng=rng)
    return _Observer(world, seed)


def _age_survey(world: World) -> dict:
    """Fixed-stat first decline is a hazard statistic, not an observed death date."""
    survey = {}
    for race in world.setting_bundle.world_definition.races:
        actor = Character("Survey", 0, "Non-binary", race.name, "Mage", char_id="survey", constitution=50)
        stages = life_stages(actor, world)
        survival = 1.0
        while survival > 0.5:
            actor.age += 1
            survival *= 1.0 - natural_death_chance(actor, world)
        median = round(actor.age / stages.lifespan, 3)
        end_values = []
        for trial in range(40):
            rng = random.Random(trial)
            actor.age, actor.dexterity = 0, 50
            while stages.band(actor.age + 1) in ("young", "prime"):
                actor.age += 1
            while stages.band(actor.age + 1) == "middle":
                resolve_aging_event(actor, world, rng)
            end_values.append(actor.dexterity)
        survey[race.name] = {
            "mature_from": next(n for n in range(max(18, stages.lifespan) + 1) if stages.mature(n)),
            "random_range": stages.age_range(16, 55),
            "median_first_decline_ratio": median,
            "mean_dexterity_after_middle": round(mean(end_values), 2),
        }
    return survey


def _digest(value) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _round_trip(sim: Simulator, target: Path) -> None:
    if not save_simulation(sim, str(target)):
        raise RuntimeError(f"Could not save {target}")
    loaded = load_simulation(str(target))
    if loaded is None:
        raise RuntimeError(f"Could not reload {target}")
    if loaded.world.setting_bundle.to_dict() != sim.world.setting_bundle.to_dict():
        raise AssertionError("Lifecycle settings changed after save/load")
    fields = ("char_id", "race", "job", "age", "skills", "known_languages", "abilities", "alive", "spouse_id")
    original = [[getattr(c, key) for key in fields] for c in sim.world.characters]
    restored = [[getattr(c, key) for key in fields] for c in loaded.world.characters]
    if restored != original:
        raise AssertionError("Life-stage or ability data changed after save/load")


def audit(seed: int, years: int, reference: int | None = 80, save: Path | None = None) -> dict:
    sim = _build(seed, reference)
    sim.advance_years(years)
    world = sim.world
    metrics = collect_world_health_metrics(world)
    with TemporaryDirectory() as scratch:
        _round_trip(sim, save or Path(scratch) / "audit.json")
    return {
        "seed": seed,
        "years": years,
        "reference": reference,
        "lifecycle_round_trip": True,
        "participants": dict(sim.counts),
        "under_twelve": dict(sim.under_twelve),
        "below_maturity": dict(sim.immature),
        "health": {k: metrics[k] for k in (
            "alive", "marriage_count", "birth_count", "immigration_count", "adventure_outcomes",
            "combat_event_count", "combat_round_count", "magic_combat_action_count",
            "estimated_world_save_json_bytes", "event_record_count",
        )},
        "retained_event_signature": _digest([
            (e.kind, e.year, e.primary_actor_id, e.secondary_actor_ids) for e in world.event_records
        ]),
        "character_signature": _digest([c.to_dict() for c in world.characters]),
        "simulation_rng_signature": _digest(sim.rng.getstate()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=[7, 14, 42])
    parser.add_argument("--years", type=int, default=30)
    parser.add_argument("--locale", choices=("ja", "en"), default="en")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--reference", type=int, default=80)
    modes.add_argument("--legacy", action="store_true")
    parser.add_argument("--save", type=Path, help="Write a playable snapshot for a single seed at a new path.")
    args = parser.parse_args()
    if args.years < 0:
        parser.error("--years must not be negative")
    if not args.legacy and args.reference <= 18:
        parser.error("--reference must be an integer greater than 18")
    if args.save and (len(args.seeds) != 1 or args.save.exists()):
        parser.error("--save requires a single seed and an unused file path")
    set_locale(args.locale)
    reference = None if args.legacy else args.reference
    survey = _age_survey(_build(args.seeds[0], reference).world)
    runs = [audit(seed, args.years, reference, args.save) for seed in args.seeds]
    print(json.dumps({"survey": survey, "runs": runs}, ensure_ascii=False, indent=2))
    return int(reference is not None and any(run["below_maturity"] for run in runs))


if __name__ == "__main__":
    raise SystemExit(main())
