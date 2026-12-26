"""Read-only dictionary, paradigm and interlinear previews shared with gameplay."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from ..language.chronology import GENERATOR_VERSION
from ..language.features import adaptation
from ..language.grammar import LanguageGrammar
from ..language.history_validation import validate_language_history
from ..language.khazic import pass_grammar
from ..language.loan_history import loan_at
from ..language.state import LanguageEvolutionRecord
from .setting_bundle import DEFAULT_AETHORIA_BUNDLE_PATH, load_setting_bundle

COMMANDS = ("preview-lexicon", "preview-paradigm", "preview-utterance", "export-language", "trace-sound-changes")


def add_arguments(parser: argparse.ArgumentParser, command: str) -> None:
    parser.add_argument("bundle", nargs="?", default=str(DEFAULT_AETHORIA_BUNDLE_PATH))
    parser.add_argument("--language", default="", required=command == "trace-sound-changes")
    parser.add_argument("--year", type=int)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--history", type=Path)
    source.add_argument("--grey-pass", action="store_true")
    parser.add_argument("--base-year", type=int, default=1000)
    if command == "trace-sound-changes":
        word = parser.add_mutually_exclusive_group(required=True)
        word.add_argument("--text")
        word.add_argument("--root")
        parser.set_defaults(func=trace_sound_changes)
        return
    parser.add_argument("--locale", choices=("ja", "en"), default="ja")
    parser.add_argument("--roots", "--root", default="")
    parser.add_argument("--frame", default="gate_closed")
    parser.add_argument("--person", default="")
    parser.add_argument("--format", choices=("text", "json", "tsv"),
                        default="json" if command == "export-language" else "text")
    parser.add_argument("--json", action="store_const", const="json", dest="format")
    parser.set_defaults(func=preview)


def _load(args: argparse.Namespace) -> LanguageGrammar:
    world = load_setting_bundle(args.bundle).world_definition
    if args.grey_pass:
        return pass_grammar(world, base_year=args.base_year)
    history: list[LanguageEvolutionRecord] = []
    if args.history:
        rows = json.loads(args.history.read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not all(isinstance(item, dict) for item in rows):
            raise ValueError("--history requires an array of change records")
        history = [LanguageEvolutionRecord.from_dict(row) for row in rows]
        # Validate the entire source. A preview year only changes the displayed prefix.
        last_year = max((r.year for r in history), default=args.base_year)
        validated = validate_language_history(world, history, last_year)
        if validated is not None:
            return validated
    return LanguageGrammar(world, history)


def _year(grammar: LanguageGrammar, args: argparse.Namespace) -> int:
    if args.year is not None:
        return args.year
    return max((r.year for r in grammar.history.history), default=args.base_year)


def trace_sound_changes(args: argparse.Namespace) -> int:
    grammar = _load(args)
    result = _trace_word(grammar, args.language, _year(grammar, args), root=args.root, text=args.text)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _trace_word(
    grammar: LanguageGrammar, language: str, year: int, *, root: str | None = None, text: str | None = None,
) -> dict[str, object]:
    """Trace raw ancestral input or a dictionary entry from its actual introduction."""
    if (root is None) == (text is None):
        raise ValueError("Supply one root or one ancestral input")
    stage = grammar.history.stage(language, year=year)
    word = grammar.lexicon.lookup(stage, root) if root is not None else None
    start = word.introduced if word else 0
    origin = stage.steps[start].change
    underlying = word.underlying if word else text or ""
    surface = underlying if word else underlying.lower()
    rows = []
    for step in stage.steps[start:]:
        if not step.rules:
            continue
        surface, changes = grammar.lexicon.engine.trace_stage(step.key, surface, step.rules)
        for rule, change in zip(step.rules, changes, strict=True):
            rows.append({
                "language": step.key, "year": step.change.year if step.change else None, "cursor": step.cursor,
                "source": rule.source, "target": rule.target, "before": rule.before, "after": rule.after,
                "position": rule.position, **asdict(change), "reason": change.reason,
            })
    if word and word.surface != surface:
        raise ValueError("Sound trace does not reproduce the recorded word")
    result: dict[str, object] = {
        "language": stage.key, "year": year, "stage_id": stage.stage_id, "root": root,
        "underlying": underlying, "introduced_year": origin.year if origin else None,
        "source_stage_id": word.source_stage_id if word else "", "surface": surface, "steps": rows,
    }
    if word and origin and origin.kind == "borrowing":
        result["borrowing"] = _trace_loan(grammar, stage.steps[start].cursor)
    return result


def _trace_loan(grammar: LanguageGrammar, cursor: int) -> dict[str, object]:
    loan = loan_at(grammar, cursor)
    change = loan.change
    # History records the accepted spelling. A fresh default is a comparison,
    # never an assertion that an author used these particular substitutions.
    inventory = grammar.lexicon.inventory
    pairs = adaptation(loan.source.surface, inventory(loan.source.language_key), inventory(change.language_key))
    return {
        "cursor": cursor, "language": change.language_key,
        "previous_form": loan.previous.surface if loan.previous else None,
        "source_language": loan.source.language_key, "source_root": loan.source.root_key,
        "source_form": loan.source.surface, "recorded_form": change.payload["form"],
        "default_form": "".join(new for _, new in pairs), "default_segments": pairs,
        "cause_key": change.cause_key, "cause_event_id": change.cause_event_id,
    }


def _forms(grammar: LanguageGrammar, language: str, root: str, year: int) -> Iterable[dict[str, object]]:
    if root not in grammar.lexicon.roots:
        raise ValueError(f"Unknown semantic root: {root}")
    pos = grammar.lexicon.roots[root].part_of_speech
    markers = [m.morpheme_key for m in grammar.morphology(language, year=year).morphemes if m.applies_to == pos]
    sets = [(), *((marker,) for marker in markers)]
    if "PL" in markers and "ACC" in markers:
        sets.append(("PL", "ACC"))
    for combination in sets:
        word = grammar.inflect(language, root, combination, year=year)
        yield {
            "language": language, "root": root, "markers": "+".join(combination) or "Ø",
            "surface": word.surface, "segments": " ".join("-".join(t.segments) for t in word.tokens),
            "glosses": " ".join("-".join(t.glosses) for t in word.tokens),
            "glosses_ja": " ".join("-".join(t.glosses_ja) for t in word.tokens),
        }


def _dictionary(grammar: LanguageGrammar, language: str, keys: list[str], year: int) -> Iterable[dict[str, object]]:
    for key in keys:
        word = grammar.lexeme(language, key, year=year)
        root = grammar.lexicon.roots[key]
        yield {
            "language": language, "root": key, "part_of_speech": word.part_of_speech,
            "surface": word.surface, "ja": root.gloss_ja or root.gloss_en, "en": root.gloss_en,
            "underlying": word.underlying, "origin": word.origin_kind, "etymon": word.etymon,
            "stage_forms": word.stage_forms, "source_stage_id": word.source_stage_id, "stage_id": word.stage_id,
        }


def _rows(grammar: LanguageGrammar, args: argparse.Namespace, language: str, year: int) -> Iterable[dict[str, object]]:
    roots = [k.strip() for k in args.roots.split(",") if k.strip()]
    if args.command == "preview-paradigm":
        for key in roots or ["gate"]:
            yield from _forms(grammar, language, key, year)
    elif args.command == "preview-utterance":
        bindings = {"person": args.person} if args.person else {}
        text = grammar.utterance(language, args.frame, year=year, bindings=bindings)
        yield {**text.to_dict(), "ja": text.lines("ja"), "en": text.lines("en"),
               "clause_order": grammar.syntax(language, year=year).clause_order}
    else:
        yield from _dictionary(grammar, language, roots or sorted(grammar.lexicon.roots), year)


def _export(grammar: LanguageGrammar, args: argparse.Namespace, language: str, year: int) -> dict[str, object]:
    examples = []
    for frame in grammar.frames.values():
        if any(value.startswith("$") for value in frame.roles.values()):
            continue
        text = grammar.utterance(language, frame, year=year)
        examples.append({**text.to_dict(), "ja": text.lines("ja"), "en": text.lines("en")})
    return {
        "language": language, "year": year, "syntax": asdict(grammar.syntax(language, year=year)),
        "inventory": asdict(grammar.lexicon.inventory(language)),
        "morphology": grammar.morphology(language, year=year).to_dict(),
        "dictionary": list(_rows(grammar, args, language, year)), "examples": examples,
    }


def _plain(row: dict[str, object], args: argparse.Namespace) -> None:
    locale = args.locale
    if args.command == "preview-utterance":
        print(f"{row['language_key']} | {row['year']} | {row['clause_order']} | {row['stage_id']}")
        lines = row[locale]
        if isinstance(lines, tuple):
            print("\n".join(lines))
    elif args.command == "preview-paradigm":
        glosses = row["glosses_ja" if locale == "ja" else "glosses"]
        print(f"{row['language']} | {row['root']} {row['markers']} | {row['surface']} | {row['segments']} | {glosses}")
    else:
        forms = row["stage_forms"]
        trail = " > ".join(f"{key}:{form}" for key, form in forms) if isinstance(forms, tuple) else ""
        print(f"{row['language']} | {row['root']} ({row['part_of_speech']}) | {row['surface']} "
              f"| {row[locale]} | {row['origin']} | {trail}")


def preview(args: argparse.Namespace) -> int:
    grammar = _load(args)
    chronology = grammar.history
    year = _year(grammar, args)
    if args.language:
        chronology.stage(args.language, year=year)
        selected = [args.language]
    else:
        selected = sorted(
            key for key in chronology.languages
            if key not in chronology.splits or chronology.history[chronology.splits[key]].year <= year
        )
        if not selected:
            raise ValueError(f"No languages available in {year}")
    if args.command == "export-language" and args.format == "json":
        entries = [_export(grammar, args, key, year) for key in selected]
        print(json.dumps({"generator_version": GENERATOR_VERSION, "languages": entries},
                         ensure_ascii=False, sort_keys=True, indent=2))
        return 0
    rows = [row for key in selected for row in _rows(grammar, args, key, year)]
    if args.format == "json":
        print(json.dumps(rows, ensure_ascii=False, sort_keys=True, indent=2))
    elif args.format == "tsv" and rows:
        writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
        writer.writerow(rows[0])
        for row in rows:
            writer.writerow(value if isinstance(value, (int, str)) else json.dumps(value, ensure_ascii=False)
                            for value in row.values())
    else:
        for row in rows:
            _plain(row, args)
    return 0
