"""The isolated scenario's terminal adapter."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from ..i18n import get_locale, set_locale, tr
from ..ui.input_backend import StdInputBackend, normalize_command
from ..ui.ui_context import UIContext, _default_ctx
from . import storage, views
from .game import act, delegate, new_game
from .model import APPRENTICES, Millhaven

DEFAULT_SAVE = Path("millhaven.json")


def _print(ctx: UIContext, rows: list[str]) -> None:
    for row in rows:
        for line in views.wrap(row, ctx.out.get_terminal_width() - 1):
            ctx.out.print_line(line)


def _key(ctx: UIContext, message: str) -> str:
    # The standard backend collapses EOF and a blank line. Here EOF quits
    # cleanly, whereas a deliberate blank order does not end the session.
    raw = input(message) if type(ctx.inp) is StdInputBackend else ctx.inp.read_line(message)
    return normalize_command(raw)


def _write(ctx: UIContext, state: Millhaven, path: Path, *, quiet: bool = False) -> bool:
    try:
        storage.save(state, path)
    except ValueError:
        ctx.out.print_error(tr("mill.bad_save", path=path))
        return False
    except OSError:
        ctx.out.print_error(tr("mill.io", path=path))
        return False
    if not quiet:
        ctx.out.print_success(tr("mill.saved", path=path))
    return True


def _read(ctx: UIContext, path: Path) -> Millhaven | None:
    try:
        state = storage.load(path)
    except ValueError:
        ctx.out.print_error(tr("mill.bad_load", path=path))
        return None
    except OSError:
        ctx.out.print_error(tr("mill.io", path=path))
        return None
    ctx.out.print_success(tr("mill.loaded", path=path))
    return state


def _read_pages(ctx: UIContext, rows: list[str]) -> None:
    if not sys.stdin.isatty():
        _print(ctx, rows)
        return
    width = max(2, ctx.out.get_terminal_width() - 1)
    fitted = [part for row in rows for part in views.wrap(row, width)]
    size = max(1, shutil.get_terminal_size((80, 24)).lines - 4)
    pages = [fitted[start:start + size] for start in range(0, len(fitted), size)] or [[]]
    index = 0
    while True:
        _print(ctx, pages[index])
        _print(ctx, [tr("mill.reader", page=index + 1, pages=len(pages))])
        action = _key(ctx, tr("mill.reader.prompt"))
        if action == "n":
            index = min(index + 1, len(pages) - 1)
        elif action == "p":
            index = max(index - 1, 0)
        else:
            return


def _inspect(ctx: UIContext, state: Millhaven, key: str) -> bool:
    readers = {
        "m": views.map_lines, "a": views.oath_lines, "j": views.journal,
        "n": lambda game: views.lessons(game, APPRENTICES[0]),
        "u": lambda game: views.lessons(game, APPRENTICES[1]),
    }
    if key in readers:
        _read_pages(ctx, readers[key](state))
        return True
    if key == "c" and state.finished:
        choice = _key(ctx, tr("mill.compare.prompt"))
        if choice and choice in ("1", "2", "3"):
            _read_pages(ctx, views.comparison(state, int(choice) - 1))
        return True
    return False


def _transition(ctx: UIContext, state: Millhaven, key: str) -> Millhaven:
    keys = views.command_keys(state)
    if key in keys:
        return act(state, keys[key])
    if key == "w" and not state.retired:
        _print(ctx, views.delegation_lines(state))
        if _key(ctx, tr("mill.delegate_confirm")) == "y":
            return delegate(state)
    else:
        ctx.out.print_warning(tr("mill.invalid"))
    return state


def _show_transition(ctx: UIContext, before: Millhaven, after: Millhaven) -> None:
    for row in after.pressings[len(before.pressings):]:
        _print(ctx, views.record_lines(row))
        if row.lessons:
            _print(ctx, [tr(f"mill.scene.{row.fruit}")])
    if after.retired and not before.retired:
        _print(ctx, views.succession_lines())
    if after.finished:
        _print(ctx, views.epilogue(after))


def play(ctx: UIContext, state: Millhaven, *, autosave: Path | None = None, source: Path | None = None) -> Millhaven:
    _print(ctx, [tr("mill.title")])
    if state.finished:
        _print(ctx, views.epilogue(state))
    elif not state.pressings:
        _print(ctx, views.opening())
    while True:
        ctx.out.print_separator("-", width=max(1, min(ctx.out.get_terminal_width() - 2, 62)))
        _print(ctx, views.board(state, ctx.out.get_terminal_width() - 1))
        try:
            key = _key(ctx, tr("mill.prompt"))
            if key == "q":
                return state
            if not key or _inspect(ctx, state, key):
                continue
            if key == "s":
                _write(ctx, state, autosave or source or DEFAULT_SAVE)
                continue
            updated = _transition(ctx, state, key)
        except EOFError:
            return state
        if updated is not state and (autosave is None or _write(ctx, updated, autosave, quiet=True)):
            _show_transition(ctx, state, updated)
            state = updated


def main(argv: list[str] | None = None, ctx: UIContext | None = None) -> None:
    previous = get_locale()
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--lang", choices=("ja", "en"), default="ja")
    locale, _ = parser.parse_known_args(argv)
    set_locale(locale.lang)
    try:
        parser = argparse.ArgumentParser(description=tr("mill.title"), allow_abbrev=False)
        parser.add_argument("--lang", choices=("ja", "en"), default="ja", help=tr("mill.flag.lang"))
        parser.add_argument("--load", type=Path, help=tr("mill.flag.load"))
        parser.add_argument("--save", type=Path, help=tr("mill.flag.save"))
        args = parser.parse_args(argv)
        ctx = _default_ctx(ctx)
        state = _read(ctx, args.load) if args.load else new_game()
        if state is None or (args.save and not _write(ctx, state, args.save)):
            raise SystemExit(2)
        play(ctx, state, autosave=args.save, source=args.load)
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    finally:
        set_locale(previous)
