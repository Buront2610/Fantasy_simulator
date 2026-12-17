"""A read-only decision ledger, plus optional Rich presentation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rich.console import Console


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


def _render_rich_offers(console: Console, board: DecisionBoard) -> None:
    from rich.cells import cell_len
    from rich.table import Table
    from rich.text import Text

    width = console.size.width
    console.print(Text(f"── {board.offers_heading}", style="bold cyan"), overflow="fold")
    if width >= 76:
        table = Table.grid(padding=(0, 2))
        table.add_column(style="bold cyan", no_wrap=True)
        table.add_column(style="bold", overflow="fold")
        table.add_column(no_wrap=True)
        table.add_column(overflow="fold")
        for offer in board.offers:
            table.add_row(Text(offer.key), Text(offer.task), Text(offer.timing), Text(offer.detail))
        console.print(table)
        return
    for offer in board.offers:
        action = Text(offer.key, style="bold cyan") + Text("  " + offer.task, style="bold")
        if cell_len(action.plain + "  " + offer.timing) <= width:
            action.append("  " + offer.timing)
            if cell_len(action.plain + "  " + offer.detail) <= width:
                action.append("  " + offer.detail)
                console.print(action, overflow="fold")
                continue
            continuation = offer.detail
        else:
            continuation = offer.timing
            if cell_len("   " + continuation + "  " + offer.detail) <= width:
                continuation += "  " + offer.detail
            else:
                continuation += "\n" + offer.detail
        console.print(action, overflow="fold")
        for line in Text(continuation).wrap(console, max(1, width - 3), overflow="fold"):
            console.print(Text("   ") + line, overflow="fold")


def _render_rich_commands(console: Console, line: str) -> None:
    from rich.cells import cell_len
    from rich.text import Text

    row = ""
    for segment in line.split("  "):
        combined = f"{row}  {segment}" if row else segment
        if row and cell_len(combined) > console.size.width:
            console.print(Text(row, style="cyan"), overflow="fold")
            row = segment
        else:
            row = combined
    console.print(Text(row, style="cyan"), overflow="fold")


def render_rich_board(console: Console, board: DecisionBoard) -> None:
    """No framing at narrow widths; use a comparison grid when it fits."""
    from rich.text import Text

    if board.status:
        console.print(Text(board.status, style="bold cyan"), overflow="fold")
        console.print(Text(board.goal, style="bold"), overflow="fold")
    for line in board.warnings:
        console.print(Text(line, style="bold yellow"), overflow="fold")
    for line in board.context:
        console.print(Text(line), overflow="fold")
    if board.offers:
        _render_rich_offers(console, board)
    for line in board.commands:
        _render_rich_commands(console, line)
    # Many available orders can push the warnings into scrollback on a
    # small viewport. Repeat those requiring a decision today by the prompt.
    if board.priority_footer and (console.size.width < 60 or console.size.height < 24):
        console.print(Text(board.status, style="bold cyan"), overflow="fold")
        for line in board.priority_footer:
            console.print(Text(line, style="bold yellow"), overflow="fold")
