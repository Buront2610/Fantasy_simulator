"""Family-tree summary and read-only individual/pair lookup."""

from __future__ import annotations

from typing import Any

from ..character_model.family_tree import render_family_tree_lines
from ..character_model.kinship import build_kinship_index
from ..i18n import tr
from .kinship_presenter import comparison_lines, custom_lines, lineage_lines, member_label
from .screen_input import _get_numeric_choice
from .ui_context import UIContext, _default_ctx


def _show_family_tree(sim: Any, ctx: UIContext | None = None) -> None:
    ctx = _default_ctx(ctx)
    index = build_kinship_index(sim.world)
    ctx.out.print_line()
    for line in render_family_tree_lines(sim.world, kinship=index):
        ctx.out.print_line(f"  {line}")
    people = list(index.members)
    if not people:
        ctx.inp.pause()
        return
    ctx.out.print_heading(f"  {tr('kinship.pick_heading')}")
    for number, char_id in enumerate(people, 1):
        ctx.out.print_line(f"  {number}. {member_label(index, char_id)} [{char_id}]")
    choice = _get_numeric_choice(f"  {tr('kinship.pick_subject')}", len(people), ctx=ctx, retry=True)
    if choice is None:
        return
    subject = people[choice]
    ctx.out.print_heading(tr("kinship.lineage_title", name=member_label(index, subject)))
    for line in lineage_lines(index, subject):
        ctx.out.print_wrapped(line, indent=2)
    while True:
        compare = _get_numeric_choice(f"  {tr('kinship.pick_other')}", len(people), ctx=ctx, retry=True)
        if compare is None:
            return
        if compare != choice:
            break
        ctx.out.print_warning(tr("kinship.same_person"))
    other = people[compare]
    ctx.out.print_heading(
        tr("kinship.compare_title", first=member_label(index, subject), second=member_label(index, other)),
    )
    for line in comparison_lines(index, subject, other):
        ctx.out.print_wrapped(line, indent=2)
    for line in custom_lines(sim.world, index, subject, other):
        ctx.out.print_wrapped(line, indent=2)
    ctx.inp.pause()
