"""Thin terminal adapter, also used by python -m fantasy_simulator --grey-pass."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..i18n import get_locale, set_locale, tr
from ..ui.render_backend import RichRenderBackend, print_rich_decision_board
from ..ui.input_backend import normalize_command
from ..ui.ui_context import UIContext, _default_ctx
from . import storage, views
from .game import act, choices, new_game
from .model import GreyPass
from .reader import show_reader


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


def _ending(ctx: UIContext, state: GreyPass) -> None:
    rows = views.epilogue(state)
    if rows and isinstance(ctx.out, RichRenderBackend):
        ctx.out.print_line()
        ctx.out.print_heading(rows[0])
        rows = rows[1:]
    _lines(ctx, rows)


def _opening(ctx: UIContext, state: GreyPass) -> None:
    ctx.out.print_heading(tr("gp.title"))
    if state.finished:
        _ending(ctx, state)
        return
    ctx.out.print_heading(tr("gp.front"))
    _lines(ctx, [tr("gp.start"), tr("gp.question"), *views.map_lines(state)[:3]])
    ctx.out.print_heading(tr("gp.second"))
    _lines(ctx, [tr("gp.rules")])
    if not isinstance(ctx.out, RichRenderBackend):
        _lines(ctx, [tr("gp.orders")])


def play(ctx: UIContext, state: GreyPass, *, autosave: Path | None = None, source: Path | None = None) -> None:
    _opening(ctx, state)
    readers = {"a": views.archive, "m": views.map_lines, "j": views.journal, "o": views.observer}
    while True:
        width = ctx.out.get_terminal_width()
        ctx.out.print_separator(width=max(1, min(width - 2, 62)))
        if isinstance(ctx.out, RichRenderBackend):
            print_rich_decision_board(ctx.out, views.decision_board(state))
        else:
            _lines(ctx, views.board(state, width=width))
        key = normalize_command(ctx.inp.read_line(tr("gp.prompt")))
        if key in ("", "q"):
            return
        if state.finished and state.lesson:
            readers["l"] = views.lecture
        if key in readers:
            show_reader(ctx, state, key, readers)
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
            _ending(ctx, state)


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
