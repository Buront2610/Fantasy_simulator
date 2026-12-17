"""Authoring commands for branching an existing simulation and reading its language history."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING

from ..world_language.branches import register_daughter_language
from ..world_language.inscriptions import grammar_for

if TYPE_CHECKING:
    from ..simulation import Simulator


def _load(source: str) -> Simulator:
    from ..persistence.save_load import load_simulation_with_reason

    sim, reason = load_simulation_with_reason(source)
    if sim is None:
        raise ValueError(f"{source}: {reason}")
    return sim


def _split(args: argparse.Namespace) -> int:
    from ..persistence.save_load import save_simulation

    output = Path(args.output_save)
    if output.exists() or output.is_symlink():
        raise ValueError(f"{output}: already exists")
    sim = _load(args.input_save)
    split = register_daughter_language(
        sim.world, parent_key=args.parent, language_key=args.language,
        display_name=args.name, evolution_interval_years=args.interval,
    )
    if not save_simulation(sim, str(output)):
        raise ValueError(f"{output}: save failed")
    print(json.dumps(split.to_dict(), ensure_ascii=False))
    return 0


def _inspect(args: argparse.Namespace) -> int:
    world = _load(args.input_save).world
    year = world.year if args.year is None else args.year
    if year > world.year:
        raise ValueError(f"{year}: after the saved year ({world.year})")
    if args.marker and not args.root:
        raise ValueError("--marker requires --root")
    grammar = grammar_for(world)
    stage = grammar.history.stage(args.language, year=year, cursor=args.cursor)
    result = {
        "year": year, "language_key": stage.key, "stage_id": stage.stage_id,
        "lineage": list(dict.fromkeys(step.language.language_key for step in stage.steps)),
        "syntax": asdict(grammar.syntax(stage.key, year=year, cursor=args.cursor)),
    }
    if args.root:
        word = grammar.inflect(stage.key, args.root, args.marker, year=year, cursor=args.cursor)
        result["word"] = {"surface": word.surface, "tokens": [token.to_dict() for token in word.tokens]}
    print(json.dumps(result, ensure_ascii=False))
    return 0


def add_split_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("input_save")
    parser.add_argument("output_save")
    parser.add_argument("--parent", required=True)
    parser.add_argument("--language", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--interval", type=int)
    parser.set_defaults(func=_split)


def add_inspection_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("input_save")
    parser.add_argument("--language", required=True)
    parser.add_argument("--year", type=int)
    parser.add_argument("--cursor", type=int)
    parser.add_argument("--root")
    parser.add_argument("--marker", action="append", default=[])
    parser.set_defaults(func=_inspect)
