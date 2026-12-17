"""Thin terminal adapter, also used by python -m fantasy_simulator --grey-pass."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..i18n import get_locale, set_locale, tr
from ..ui.ui_context import UIContext, _default_ctx
from . import storage, views
from .game import act, choices, new_game
from .model import GreyPass


def _lines(ctx: UIContext, rows: list[str]) -> None:
    for line in rows:
        ctx.out.print_line(line)


def _write(ctx: UIContext, state: GreyPass, path: Path, *, quiet: bool = False) -> bool:
    try:
        storage.save(state, path)
    except ValueError:
        ctx.out.print_error(tr("gp.bad_save", path=path))
        return False
    except OSError:
        ctx.out.print_error(tr("gp.io", path=path))
        return False
    if not quiet:
        ctx.out.print_success(tr("gp.saved", path=path))
    return True


def _read(ctx: UIContext, path: Path) -> GreyPass | None:
    try:
        state = storage.load(path)
    except FileNotFoundError:
        ctx.out.print_error(tr("gp.missing", path=path))
    except OSError:
        ctx.out.print_error(tr("gp.io", path=path))
    except ValueError:
        ctx.out.print_error(tr("gp.bad_load", path=path))
    else:
        ctx.out.print_success(tr("gp.loaded", path=path))
        return state
    return None


def _opening(ctx: UIContext, state: GreyPass) -> None:
    ctx.out.print_heading(tr("gp.title"))
    if state.finished:
        _lines(ctx, views.epilogue(state))
        return
    ctx.out.print_heading(tr("gp.front"))
    _lines(ctx, [tr("gp.start"), tr("gp.question"), *views.map_lines(state)[:3]])
    ctx.out.print_heading(tr("gp.second"))
    _lines(ctx, [tr("gp.rules"), tr("gp.orders")])


def play(ctx: UIContext, state: GreyPass, *, autosave: Path | None = None, source: Path | None = None) -> None:
    _opening(ctx, state)
    readers = {"a": views.archive, "m": views.map_lines, "j": views.journal, "o": views.observer}
    while True:
        ctx.out.print_separator()
        _lines(ctx, views.board(state))
        key = ctx.inp.read_line(tr("gp.prompt")).strip().lower()
        if key in ("", "q"):
            return
        if state.finished and state.lesson:
            readers["l"] = views.lecture
        if key in readers:
            _lines(ctx, readers[key](state))
            continue
        if key == "s":
            _write(ctx, state, autosave or source or Path("grey_pass.json"))
            continue
        commands = {views.KEYS[command]: command for command in choices(state)}
        if key not in commands:
            ctx.out.print_warning(tr("gp.invalid"))
            continue
        start = len(state.events)
        act(state, commands[key])
        _lines(ctx, views.journal(state, start))
        if autosave is not None:
            _write(ctx, state, autosave, quiet=True)
        if state.finished:
            _lines(ctx, views.epilogue(state))


def main(argv: list[str] | None = None, ctx: UIContext | None = None) -> None:
    previous = get_locale()
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--lang", choices=("ja", "en"), default="ja")
    locale, _ = parser.parse_known_args(argv)
    set_locale(locale.lang)
    try:
        parser = argparse.ArgumentParser(description=tr("gp.title"), allow_abbrev=False)
        parser.add_argument("--lang", choices=("ja", "en"), default="ja", help=tr("gp.lang_help"))
        parser.add_argument("--load", type=Path, help=tr("gp.load_help"))
        parser.add_argument("--save", type=Path, help=tr("gp.save_help"))
        args = parser.parse_args(argv)
        ctx = _default_ctx(ctx)
        state = _read(ctx, args.load) if args.load else new_game()
        if state is None:
            raise SystemExit(2)
        if args.save and not _write(ctx, state, args.save):
            raise SystemExit(2)
        play(ctx, state, autosave=args.save, source=args.load)
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    finally:
        set_locale(previous)
