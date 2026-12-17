"""A read-only decision ledger, plus optional Rich presentation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:
    from rich.console import Console, ConsoleRenderable


@dataclass(frozen=True)
class DecisionOffer:
    key: str
    task: str
    timing: str
    detail: str
    plain_action: str


@dataclass(frozen=True)
class DecisionBoard:
    """Localized fields in reading order; no input or domain state."""

    status: str
    goal: str
    warnings: tuple[str, ...]
    context: tuple[str, ...]
    offers: tuple[DecisionOffer, ...]
    commands: tuple[str, ...]
    offers_heading: str = ""
    priority_footer: tuple[str, ...] = ()
    urgent: str = ""


def _rich_offers(console: Console, board: DecisionBoard) -> Iterator[ConsoleRenderable]:
    from rich.cells import cell_len
    from rich.table import Table
    from rich.text import Text

    width = console.size.width
    yield Text(f"── {board.offers_heading}", style="bold cyan", overflow="fold")
    if width >= 76:
        table = Table.grid(padding=(0, 2))
        table.add_column(style="bold cyan", no_wrap=True)
        table.add_column(style="bold", overflow="fold")
        table.add_column(no_wrap=True)
        table.add_column(overflow="fold")
        for offer in board.offers:
            table.add_row(Text(offer.key), Text(offer.task), Text(offer.timing), Text(offer.detail))
        yield table
        return
    for offer in board.offers:
        action = Text(offer.key, style="bold cyan") + Text("  " + offer.task, style="bold")
        if cell_len(action.plain + "  " + offer.timing) <= width:
            action.append("  " + offer.timing)
            if cell_len(action.plain + "  " + offer.detail) <= width:
                action.append("  " + offer.detail)
                action.overflow = "fold"
                yield action
                continue
            continuation = offer.detail
        else:
            continuation = offer.timing
            if cell_len("   " + continuation + "  " + offer.detail) <= width:
                continuation += "  " + offer.detail
            else:
                continuation += "\n" + offer.detail
        action.overflow = "fold"
        yield action
        for line in Text(continuation).wrap(console, max(1, width - 3), overflow="fold"):
            yield Text("   ", overflow="fold") + line


def _rich_commands(console: Console, line: str) -> Iterator[ConsoleRenderable]:
    from rich.cells import cell_len
    from rich.text import Text

    row = ""
    for segment in line.split("  "):
        combined = f"{row}  {segment}" if row else segment
        if row and cell_len(combined) > console.size.width:
            yield Text(row, style="cyan", overflow="fold")
            row = segment
        else:
            row = combined
    yield Text(row, style="cyan", overflow="fold")


def _rich_rows(console: Console, board: DecisionBoard) -> Iterator[ConsoleRenderable]:
    from rich.text import Text

    if board.status:
        yield Text(board.status, style="bold cyan", overflow="fold")
        yield Text(board.goal, style="bold", overflow="fold")
    for line in board.warnings:
        yield Text(line, style="bold yellow", overflow="fold")
    for line in board.context:
        yield Text(line, overflow="fold")
    if board.offers:
        yield from _rich_offers(console, board)
    for line in board.commands:
        yield from _rich_commands(console, line)


def render_rich_board(console: Console, board: DecisionBoard) -> None:
    """Retain decision-critical information by the prompt when the board scrolls."""
    from rich.console import Group
    from rich.text import Text

    rows = tuple(_rich_rows(console, board))
    size = console.size
    # Keep one physical line free for the prompt. Measure with Rich so
    # CJK wrapping and table height are counted like the actual output.
    overflow = (console.is_terminal and bool(board.status)
                and len(console.render_lines(Group(*rows), pad=False)) >= size.height)
    for row in rows:
        console.print(row)
    old_footer = board.priority_footer and (size.width < 60 or size.height < 24)
    if overflow or old_footer:
        console.print(Text(board.status, style="bold cyan"), overflow="fold")
        if overflow:
            console.print(Text(board.goal, style="bold"), overflow="fold")
            if board.urgent:
                console.print(Text(board.urgent, style="bold yellow"), overflow="fold")
        for line in board.priority_footer:
            console.print(Text(line, style="bold yellow"), overflow="fold")
