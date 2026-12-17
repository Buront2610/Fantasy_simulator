"""An in-place reading stop between Grey Pass orders, without game actions."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable, Iterator, Mapping

from ..i18n import tr
from ..ui.input_backend import normalize_command
from ..ui.ui_context import UIContext
from ..world_map.display_width import display_width
from .model import GreyPass

Reader = Callable[[GreyPass], list[str]]


def _fold(line: str, width: int) -> Iterator[str]:
    """Use display cells, preserving every character and preferring spaces."""
    while display_width(line) > width:
        cells = 0
        boundary = 0
        for index, char in enumerate(line):
            cells += display_width(char)
            if cells > width:
                break
            if char.isspace():
                boundary = index + 1
        else:
            break
        end = boundary or max(1, index)
        yield line[:end]
        line = line[end:]
    yield line


def _pages(rows: list[str], width: int, height: int, footer: str, prompt: str) -> list[list[str]]:
    # Leave room for the page heading, the keys reference and the input prompt.
    # Reserve one extra cell in the prompt when counting its wrapping.
    body_size = max(1, height - 2 - len(list(_fold(footer, width))) - len(list(_fold(prompt + "m", width))))
    fitted = [part for row in rows for line in row.split("\n") for part in _fold(line, width)]
    return [fitted[start:start + body_size] for start in range(0, len(fitted), body_size)] or [[]]


def _show(ctx: UIContext, heading: str, page: list[str], footer: str, width: int) -> None:
    for line in _fold(heading, width):
        ctx.out.print_heading(line)
    for line in page:
        ctx.out.print_line(line)
    for line in _fold(footer, width):
        ctx.out.print_dim(line)


def show_reader(ctx: UIContext, state: GreyPass, key: str, readers: Mapping[str, Reader]) -> None:
    """Ensure only a subsequent board prompt can consume an order or save key."""
    if not sys.stdin.isatty():
        for line in readers[key](state):
            ctx.out.print_line(line)
        return
    prompt = tr("gp.reader.back")
    footer = tr("gp.reader.keys", views="/".join(readers))
    rows = readers[key](state)
    page = 0
    while True:
        width = max(2, ctx.out.get_terminal_width() - 1)
        height = shutil.get_terminal_size(fallback=(80, 24)).lines
        pages = _pages(rows, width, height, footer, prompt)
        page = min(page, len(pages) - 1)
        heading = tr("gp.reader.page", view=tr("gp.reader." + key), page=page + 1, count=len(pages))
        _show(ctx, heading, pages[page], footer, width)
        action = normalize_command(ctx.inp.read_line(prompt))
        if not action or action == "x":
            return
        if action in readers:
            key, page = action, 0
            rows = readers[key](state)
        elif action == "n":
            page = min(page + 1, len(pages) - 1)
        elif action == "p":
            page = max(0, page - 1)
