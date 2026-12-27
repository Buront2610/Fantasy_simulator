"""
fantasy_simulator/main.py - CLI entry point logic for the Fantasy Simulator.

Display helpers  -> ui/ui_helpers.py
Screen functions -> ui/screens.py
UI context       -> ui/ui_context.py
"""

from __future__ import annotations

import sys

from .i18n import set_locale, tr
from .ui.screen_language import _select_language
from .ui.title_screen import render_title_screen
from .ui.ui_context import UIContext, _default_ctx


def main(ctx: UIContext | None = None) -> None:
    if sys.argv[1:2] == ["--millhaven"]:
        from .millhaven.cli import main as play_millhaven
        play_millhaven(sys.argv[2:], ctx)
        return
    if sys.argv[1:2] == ["--grey-pass"]:
        from .grey_pass.cli import main as play_grey_pass
        play_grey_pass(sys.argv[2:], ctx)
        return
    ctx = _default_ctx(ctx)
    out = ctx.out

    set_locale("ja")
    if sys.argv[1:2] == ["--crossroads"]:
        from .ui.screen_crossroads import start_crossroads
        from .ui.screen_results import _show_results

        _show_results(start_crossroads(sys.argv[2:], ctx), ctx=ctx)
    else:
        render_title_screen(ctx)

    while True:
        out.print_line()
        out.print_separator("=")
        out.print_heading(f"  {tr('main_menu')}")
        out.print_separator("=")
        choice = ctx.choose_key(
            tr("main_menu_prompt"),
            [
                ("start_new_sim", tr("start_new_sim")),
                ("create_custom_sim", tr("create_custom_sim")),
                ("load_saved_sim", tr("load_saved_sim")),
                ("read_world_lore", tr("read_world_lore")),
                ("language_menu", tr("language_menu")),
                ("exit", tr("exit")),
            ],
            default="1",
        )

        if choice == "start_new_sim":
            from .ui.screen_setup import screen_new_simulation

            screen_new_simulation(ctx=ctx)
        elif choice == "create_custom_sim":
            from .ui.screen_setup import screen_custom_simulation

            screen_custom_simulation(ctx=ctx)
        elif choice == "load_saved_sim":
            from .ui.screen_persistence import _load_simulation_snapshot
            from .ui.screen_results import _show_results

            sim = _load_simulation_snapshot(ctx=ctx)
            if sim is not None:
                _show_results(sim, ctx=ctx, has_unsaved_changes=False)
        elif choice == "read_world_lore":
            from .ui.screen_lore import screen_world_lore

            screen_world_lore(ctx=ctx)
        elif choice == "language_menu":
            _select_language(ctx=ctx)
        else:
            out.print_line()
            out.print_heading(f"  {tr('farewell')}")
            out.print_line()
            sys.exit(0)
