"""
render_backend.py - Abstract rendering interface for the CLI.

Defines ``RenderBackend`` so that the actual output mechanism (plain
``print()``, Rich console, Textual widgets, …) can be swapped without
touching input or domain code.
"""

from __future__ import annotations

import os
import textwrap
from typing import List, Optional, Protocol, Tuple, runtime_checkable

from .decision_board import DecisionBoard


@runtime_checkable
class RenderBackend(Protocol):
    """Minimal contract every output provider must satisfy."""

    def print_line(self, text: str = "") -> None:
        """Print a single line of text."""
        ...  # pragma: no cover

    def print_heading(self, text: str) -> None:
        """Print a heading / title line."""
        ...  # pragma: no cover

    def print_separator(self, char: str = "=", width: int = 62) -> None:
        """Print a horizontal separator."""
        ...  # pragma: no cover

    def print_error(self, text: str) -> None:
        """Print an error message (e.g. in red)."""
        ...  # pragma: no cover

    def print_success(self, text: str) -> None:
        """Print a success message (e.g. in green)."""
        ...  # pragma: no cover

    def print_warning(self, text: str) -> None:
        """Print a warning message (e.g. in yellow)."""
        ...  # pragma: no cover

    def print_wrapped(self, text: str, indent: int = 4) -> None:
        """Print word-wrapped text with the given indentation."""
        ...  # pragma: no cover

    def print_dim(self, text: str) -> None:
        """Print dimmed / muted text."""
        ...  # pragma: no cover

    def print_highlighted(self, text: str) -> None:
        """Print highlighted / accented text (e.g. in cyan)."""
        ...  # pragma: no cover

    def print_menu(
        self,
        prompt: str,
        key_label_pairs: List[Tuple[str, str]],
        default: Optional[str] = None,
    ) -> None:
        """Render a numbered menu.

        Displays *prompt* as a heading, then each ``(key, label)`` pair as
        a numbered item.  The selected item is not read here — that is
        handled by ``InputBackend.read_menu_key()``.
        """
        ...  # pragma: no cover

    def format_status(self, text: str, positive: bool) -> str:
        """Return *text* formatted as positive (green) or negative (red).

        Intended for embedding inside a larger ``print_line`` call where
        only part of the string carries semantic colour — e.g. a roster
        row or a progress line with an inline alive-count.
        Plain / test backends may return *text* unchanged.
        """
        ...  # pragma: no cover

    def print_panel(self, title: str, text: str) -> None:
        """Print a titled panel block."""
        ...  # pragma: no cover

    def get_terminal_width(self) -> int:
        """Return best-effort terminal width in columns."""
        ...  # pragma: no cover


class PrintRenderBackend:
    """Default backend that delegates to plain ``print()`` with ANSI codes."""

    def print_line(self, text: str = "") -> None:
        print(text)

    def print_heading(self, text: str) -> None:
        from .ui_helpers import bold
        print(bold(text))

    def print_separator(self, char: str = "=", width: int = 62) -> None:
        from .ui_helpers import _hr
        print(_hr(char, width))

    def print_error(self, text: str) -> None:
        from .ui_helpers import red
        print(red(text))

    def print_success(self, text: str) -> None:
        from .ui_helpers import green
        print(green(text))

    def print_warning(self, text: str) -> None:
        from .ui_helpers import yellow
        print(yellow(text))

    def print_wrapped(self, text: str, indent: int = 4) -> None:
        prefix = " " * indent
        for line in text.splitlines():
            if line.strip():
                for wrapped in textwrap.wrap(
                    line,
                    width=70,
                    initial_indent=prefix,
                    subsequent_indent=prefix,
                ):
                    self.print_line(wrapped)
            else:
                self.print_line()

    def print_dim(self, text: str) -> None:
        from .ui_helpers import dim
        print(dim(text))

    def print_highlighted(self, text: str) -> None:
        from .ui_helpers import cyan
        print(cyan(text))

    def print_menu(
        self,
        prompt: str,
        key_label_pairs: List[Tuple[str, str]],
        default: Optional[str] = None,
    ) -> None:
        from .ui_helpers import _render_menu
        _render_menu(prompt, key_label_pairs, default)

    def format_status(self, text: str, positive: bool) -> str:
        from .ui_helpers import green, red
        return green(text) if positive else red(text)

    def print_panel(self, title: str, text: str) -> None:
        self.print_separator("-")
        self.print_heading(f"  {title}")
        for line in text.splitlines():
            self.print_line(line)
        self.print_separator("-")

    def get_terminal_width(self) -> int:
        """Best-effort terminal width for responsive rendering."""
        import shutil

        return shutil.get_terminal_size(fallback=(80, 24)).columns


class RichRenderBackend(PrintRenderBackend):
    """Thin Rich-based shell with graceful fallback to ANSI/plain rendering."""

    def __init__(self) -> None:
        from rich.console import Console

        from .ui_helpers import _supports_color

        self._console = Console(force_terminal=None if _supports_color() else False)

    def print_line(self, text: str = "") -> None:
        from rich.text import Text

        self._console.print(Text.from_ansi(text))

    def print_heading(self, text: str) -> None:
        from rich.text import Text

        self._console.print(Text(text, style="bold"))

    def print_separator(self, char: str = "=", width: int = 62) -> None:
        from rich.text import Text

        # Leave room for the two leading spaces, even when callers use the
        # default 62-cell rule on a narrow terminal.
        from rich.cells import cell_len

        available = max(0, self._console.size.width - 2)
        repetitions = min(width, available // max(1, cell_len(char)))
        self._console.print(Text("  " + (char * repetitions), style="dim"))

    def print_error(self, text: str) -> None:
        from rich.text import Text

        self._console.print(Text(text, style="bold red"))

    def print_success(self, text: str) -> None:
        from rich.text import Text

        self._console.print(Text(text, style="bold green"))

    def print_warning(self, text: str) -> None:
        from rich.text import Text

        self._console.print(Text(text, style="bold yellow"))

    def print_dim(self, text: str) -> None:
        from rich.text import Text

        self._console.print(Text(text, style="dim"))

    def print_highlighted(self, text: str) -> None:
        from rich.text import Text

        self._console.print(Text(text, style="bold cyan"))

    def print_wrapped(self, text: str, indent: int = 4) -> None:
        from rich.text import Text

        prefix = " " * indent
        for line in text.splitlines():
            if not line.strip():
                self._console.print("")
                continue
            composed = Text(prefix) + Text.from_ansi(line)
            self._console.print(composed, overflow="fold", no_wrap=False)

    def print_menu(
        self,
        prompt: str,
        key_label_pairs: List[Tuple[str, str]],
        default: Optional[str] = None,
    ) -> None:
        from ..i18n import tr
        from rich.table import Table
        from rich.text import Text

        if prompt:
            self._console.print(Text(prompt, style="bold cyan"), overflow="fold")
        table = Table(box=None, padding=(0, 1), header_style="bold")
        table.add_column("#", justify="right", no_wrap=True, style="bold cyan")
        table.add_column(tr("menu_option_column"), overflow="fold")
        for i, (_, label) in enumerate(key_label_pairs, 1):
            label_text = Text(label)
            if default == str(i):
                label_text.append(f" ({tr('menu_default_short')})", style="dim")
            table.add_row(str(i), label_text)
        self._console.print(table)

    def print_panel(self, title: str, text: str) -> None:
        from rich.cells import cell_len
        from rich.panel import Panel
        from rich.text import Text

        body = Text.from_ansi(text)
        width = self.get_terminal_width()
        if any(cell_len(line) + 2 > width for line in body.plain.splitlines()):
            # A wide atlas can fit the terminal but not the enclosing border.
            self.print_heading(title)
            self._console.print(body, overflow="fold")
            return
        self._console.print(
            Panel(
                body,
                title=Text(title),
                border_style="blue",
                expand=False,
                padding=(0, 0),
            )
        )

    def format_status(self, text: str, positive: bool) -> str:
        from .ui_helpers import green, red

        return green(text) if positive else red(text)

    def get_terminal_width(self) -> int:
        return self._console.size.width


def print_rich_decision_board(backend: RichRenderBackend, board: DecisionBoard) -> None:
    """Print an optional Rich-specific view without extending RenderBackend."""
    from .decision_board import render_rich_board

    render_rich_board(backend._console, board)


def create_default_render_backend() -> RenderBackend:
    """Return default render backend.

    Default is ``PrintRenderBackend`` for reproducibility.  Set
    ``FANTASY_SIMULATOR_UI_BACKEND=rich`` to opt in to Rich.
    """
    selected = os.getenv("FANTASY_SIMULATOR_UI_BACKEND", "").strip().lower()
    if selected in {"", "plain", "print"}:
        return PrintRenderBackend()
    if selected not in {"rich"}:
        return PrintRenderBackend()
    try:
        return RichRenderBackend()
    except (ImportError, ModuleNotFoundError):
        return PrintRenderBackend()
