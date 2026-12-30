"""Run an ordinary campaign without player actions and keep its playable world and archaeological evidence."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import platform
from typing import Any

from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.chronicles.archive import Archive
from fantasy_simulator.chronicles.grammar import FRAMES
from fantasy_simulator.chronicles.threads import transmission
from fantasy_simulator.i18n import set_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.practice import FLUENT, SPEAKER
from fantasy_simulator.world_language.regional import ALIGNMENT, DIALECT


def _regional(sim: Simulator, archive: Archive) -> dict[str, Any]:
    """Count documents, journeys, studies and people separately, including after compaction."""
    world = sim.world
    items = list(archive.originals.values())
    dialects = {change.language_key for change in world.language_evolution_history if change.cause_key == DIALECT}
    levels = {key: [a.known_languages.get(key, 0) for a in world.characters if a.alive] for key in sorted(dialects)}
    return {
        "by_frame": Counter(i.tablet.frame_key for i in items),
        "market_journeys": sum("consignment" in e.render_params for e in world.event_records),
        "plural_texts": sum(bool(FRAMES[i.tablet.frame_key].plural) for i in items),
        "market_translations": sum("consignment" in archive.originals[k].event.render_params
                                   for k in archive.published),
        "word_journeys": sum("word_passage" in e.render_params for e in world.event_records),
        "local_variants": sum(bool(i.tablet.retained) for i in items),
        "retained_roots": Counter(root for i in items for root, _ in i.tablet.retained),
        "copies_delivered": len(archive.copies),
        "copies_returned": sum("transcription" in e.render_params["manuscript"] for e in archive.copies.values()),
        "studies_citing_copies": sum(bool(e.render_params["chronicle"].get("deliveries"))
                                     for e in archive.studies.values()),
        "dialects": len(dialects),
        "syntax_shifts": sum(c.cause_key == ALIGNMENT for c in world.language_evolution_history),
        "dialect_texts": sum(i.tablet.language_key in dialects for i in items),
        "dialect_milestones": sum("practice" in e.render_params for e in world.event_records),
        "living_by_dialect": {key: {"speakers": sum(n >= SPEAKER for n in scores),
                                    "fluent": sum(n >= FLUENT for n in scores),
                                    "learners": sum(0 < n < SPEAKER for n in scores)}
                              for key, scores in levels.items()},
    }


def measure(sim: Simulator) -> dict[str, Any]:
    world = sim.world
    archive = Archive.current(world)
    texts = [item.tablet for item in archive.originals.values()]
    sources = [event for event in world.event_records if event.tablets]
    reads = []
    for key, publication in archive.published.items():
        original = archive.originals[key]
        find = archive.finds[key]
        note = publication.render_params["chronicle"]
        reads.append({
            "source": key.source_id, "site": key.site_id, "kind": original.event.kind,
            "written": original.event.year, "language": original.tablet.language_key,
            "writers": original.tablet.culture_key,
            "found": find.year, "finder": find.primary_actor_id,
            "excavators": find.render_params["chronicle"]["culture"],
            "read": publication.year, "reader": publication.primary_actor_id, "community": note["culture"],
            "method": note["method"], "knew_language": original.tablet.language_key in note["skills"],
        })
    return {
        **_regional(sim, archive),
        "year": world.year, "originals": len(texts), "events_with_texts": len(sources),
        "multiple_cultures": sum(len({t.culture_key for t in e.tablets}) > 1 for e in sources),
        "by_culture": Counter(t.culture_key for t in texts),
        "by_language": Counter(t.language_key for t in texts),
        "finds": len(archive.finds), "translations": len(reads), "words": len(archive.words),
        "foreign_finds": sum(archive.originals[k].tablet.culture_key != e.render_params["chronicle"]["culture"]
                             for k, e in archive.finds.items()),
        "foreign_readings": sum(r["writers"] != r["community"] for r in reads),
        "foreign_after_200": sum(r["writers"] != r["community"] and r["read"] - r["written"] >= 200 for r in reads),
        "new_reader": sum(r["finder"] != r["reader"] for r in reads),
        "age_200": sum(r["read"] - r["written"] >= 200 for r in reads),
        "unfamiliar_language": sum(not r["knew_language"] for r in reads),
        "arrival_reports": sum(e.kind == "migrant_speech" for e in sources),
        "quoted_arrivals": sum(t.frame_key == "annals_arrival_quote" for t in texts),
        "borrowings": Counter(entry.cause_key for entry in world.language_evolution_history
                              if entry.kind == "borrowing"),
        "known_quotations": len(archive.quotations),
        "word_comparisons": sum(len(note.render_params["chronicle"].get("comparisons", {}))
                                for notes in archive.notes.values() for note in notes),
        "transmission_chains": len(transmission(archive)),
        "readings": reads,
    }


def audit(seed: int, years: int, output: Path) -> bool:
    output.mkdir(parents=True, exist_ok=False)
    set_locale("ja")
    sim = Simulator(campaign_world(12, seed), seed=seed, world_changes_per_year=1)
    end = sim.world.year + years
    path = output / "world.json"
    config = dict(seed=seed, years=years, population=12, world_changes_per_year=1, python=platform.python_version())
    with (output / "progress.jsonl").open("x", encoding="utf-8") as log:
        print(json.dumps(config), file=log, flush=True)
        while sim.world.year < end:
            sim.advance_years(min(50, end - sim.world.year))
            counts = measure(sim)
            counts.pop("readings")
            print(json.dumps(counts), file=log, flush=True)
            print(json.dumps({k: v for k, v in counts.items() if isinstance(v, int)}), flush=True)

    # Keep the original save. Only its disposable copy is subjected to forced history compaction.
    metrics = measure(sim)
    report = dict(config=config, metrics=metrics)
    evidence = output / "evidence.json"
    evidence.write_text(json.dumps(report, indent=2), encoding="utf-8")
    restored = load_simulation(str(path)) if save_simulation(sim, str(path)) else None
    roundtrip = restored is not None and restored.to_dict() == sim.to_dict()
    retained = False
    if restored:
        compact_world_history(restored.world, max_event_records=1, recent_years=0)
        retained = measure(Simulator.from_dict(restored.to_dict())) == metrics
    checks = {"roundtrip": roundtrip, "retained": retained}
    evidence.write_text(json.dumps({**report, "checks": checks}, indent=2), encoding="utf-8")
    print(json.dumps(checks))
    return all(checks.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--years", type=int, default=300)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the save and measurements")
    args = parser.parse_args()
    if args.years < 1 or args.output.exists():
        parser.error("Use a positive number of years and a new output directory.")
    if not audit(args.seed, args.years, args.output):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
