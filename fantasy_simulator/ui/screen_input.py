"""Shared input helpers for CLI screen flows."""

from __future__ import annotations

from typing import Optional

from ..i18n import tr
from .input_backend import parse_decimal
from .ui_context import UIContext, _default_ctx


def _get_numeric_choice(
    prompt: str, count: int, ctx: UIContext | None = None, *, retry: bool = False,
) -> Optional[int]:
    """Return a zero-based index. In retry mode only a blank line cancels."""
    ctx = _default_ctx(ctx)
    while True:
        raw = ctx.inp.read_line(prompt).strip()
        if not raw:
            return None
        if raw.isdecimal() and len(raw) <= 10:
            value = int(raw)
            if 1 <= value <= count:
                return value - 1
        ctx.out.print_warning(f"  {tr('invalid_input')}")
        if not retry:
            return None


def _read_bounded_int(
    prompt: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
    ctx: UIContext | None = None,
) -> int:
    """Read an integer response, falling back to default and clamping to bounds."""
    ctx = _default_ctx(ctx)
    raw = ctx.inp.read_line(prompt).strip()
    value = parse_decimal(raw)
    return max(minimum, min(maximum, default if value is None else value))
