"""Interactive world-map screen navigation."""

from __future__ import annotations

import shutil
from typing import Any

from ..i18n import tr, tr_term
from ..world import World
from ..assets.models import AssetRef
from .asset_presenter import asset_lines
from .screen_input import _get_numeric_choice
from .screen_history import _show_location_history_for_location
from .screen_map_payloads import (
    _render_location_detail_for_location,
    _render_region_map_for_location,
)
from .ui_context import UIContext, _default_ctx


def _show_detail_for_location(
    world: World,
    info: Any,
    loc: Any,
    ctx: UIContext | None = None,
) -> None:
    """Render the detail panel for a single location."""
    ctx = _default_ctx(ctx)
    out = ctx.out
    out.print_line()
    out.print_line(
        _render_location_detail_for_location(
            world,
            info,
            loc,
            include_observation_notes=True,
        )
    )
    for line in asset_lines(world, AssetRef("site", loc.id)):
        out.print_line(line)
    action = ctx.choose_key(
        tr("map_detail_followup_prompt"),
        [
            ("location_history", tr("map_detail_followup_location_history")),
            ("back", tr("back_to_main")),
        ],
    )
    if action == "location_history":
        _show_location_history_for_location(world, loc, ctx=ctx)


def _visible_locations(world: World, info: Any, center_loc: Any, radius: int = 2) -> list[Any]:
    cell_by_id = {c.location_id: c for c in info.cells.values()}
    center_cell = cell_by_id.get(center_loc.id)
    if center_cell is None:
        return []

    x_min = max(0, center_cell.x - radius)
    x_max = min(info.width - 1, center_cell.x + radius)
    y_min = max(0, center_cell.y - radius)
    y_max = min(info.height - 1, center_cell.y + radius)

    visible_locs = []
    for loc in sorted(world.grid.values(), key=lambda lc: lc.canonical_name):
        cell = cell_by_id.get(loc.id)
        if cell and x_min <= cell.x <= x_max and y_min <= cell.y <= y_max:
            visible_locs.append(loc)
    return visible_locs


def _print_location_choices(locations: list[Any], ctx: UIContext, *, mark_location_id: str | None = None) -> None:
    for i, loc in enumerate(locations, 1):
        marker = "@" if loc.id == mark_location_id else " "
        ctx.out.print_line(f"  {marker}{i}. {loc.canonical_name} ({tr_term(loc.region_type)})")


def _choose_location(locations: list[Any], ctx: UIContext) -> Any | None:
    idx = _get_numeric_choice(
        f"  {tr('enter_location_number')}", len(locations), ctx=ctx,
    )
    if idx is None:
        return None
    return locations[idx]


def _cue_categories_for_info(info: Any) -> list[tuple[str, str]]:
    seen: set[str] = set()
    categories: list[tuple[int, str]] = []
    category_priority = {
        "site": 10,
        "terrain": 20,
        "memory": 30,
        "route": 40,
    }
    for cell in info.cells.values():
        for cue in cell.local_feature_cues:
            if cue.category not in seen:
                seen.add(cue.category)
                categories.append((category_priority.get(cue.category, 99), cue.category))
    return [
        (category, tr(f"map_cue_category_{category}"))
        for _priority, category in sorted(categories)
    ]


def _locations_for_cue_category(world: World, info: Any, category: str) -> list[Any]:
    location_ids = {
        cell.location_id
        for cell in info.cells.values()
        if any(cue.category == category for cue in cell.local_feature_cues)
    }
    return [
        loc for loc in _all_locations(world)
        if loc.id in location_ids
    ]


def _print_cue_location_choices(info: Any, locations: list[Any], category: str, ctx: UIContext) -> None:
    cells_by_id = {cell.location_id: cell for cell in info.cells.values()}
    ctx.out.print_line()
    ctx.out.print_heading(f"  {tr('map_cue_locations_title', category=tr(f'map_cue_category_{category}'))}:")
    for i, loc in enumerate(locations, 1):
        cell = cells_by_id.get(loc.id)
        labels = []
        if cell is not None:
            labels = [cue.label for cue in cell.local_feature_cues if cue.category == category]
        suffix = f" - {', '.join(labels)}" if labels else ""
        ctx.out.print_line(f"  {i}. {loc.canonical_name} ({tr_term(loc.region_type)}){suffix}")


def _choose_location_by_local_cue(world: World, info: Any, ctx: UIContext) -> Any | None:
    categories = _cue_categories_for_info(info)
    if not categories:
        ctx.out.print_dim(f"  {tr('map_no_local_cues')}")
        return None
    category = ctx.choose_key(tr("map_cue_category_prompt"), categories)
    locations = _locations_for_cue_category(world, info, category)
    if not locations:
        ctx.out.print_dim(f"  {tr('map_no_local_cues')}")
        return None
    _print_cue_location_choices(info, locations, category, ctx)
    return _choose_location(locations, ctx)


def _choose_connected_location(world: World, info: Any, center: Any, ctx: UIContext) -> Any | None:
    """Inspect an actual route endpoint, without attempting to travel."""
    cells = {cell.location_id: cell for cell in info.cells.values()}
    links = []
    for route in info.routes:
        a, b = route.from_site_id, route.to_site_id
        other = b if a == center.id else a if b == center.id else None
        if other is not None and other in cells and other != center.id:
            links.append((cells[other].canonical_name, other, route))
    links.sort(key=lambda link: (link[0], link[1], link[2].route_id))

    ctx.out.print_heading(tr("map_route_browser_title"))
    ctx.out.print_dim(tr("map_route_browser_hint"))
    if not links:
        ctx.out.print_line(tr("map_route_browser_empty"))
        ctx.inp.pause()
        return None
    for number, (name, _, route) in enumerate(links, 1):
        status = tr("map_atlas_blocked" if route.blocked else "map_route_browser_open")
        ctx.out.print_line(f"  {number}. {name}")
        ctx.out.print_line(f"     {status} / {tr_term(route.route_type)}")
    choice = _get_numeric_choice(tr("map_route_browser_pick"), len(links), ctx=ctx, retry=True)
    return world.get_location_by_id(links[choice][1]) if choice is not None else None


def _region_drill_loop(
    world: World,
    info: Any,
    center_loc: Any,
    ctx: UIContext | None = None,
) -> None:
    """Region map loop allowing navigation to nearby sites."""
    ctx = _default_ctx(ctx)
    out = ctx.out

    while True:
        out.print_line()
        out.print_line(_render_region_map_for_location(world, info, center_loc))

        visible_locs = _visible_locations(world, info, center_loc)
        if not visible_locs:
            break

        out.print_line()
        _print_location_choices(visible_locs, ctx, mark_location_id=center_loc.id)

        sub = ctx.choose_key(
            tr("map_nav_prompt"),
            [
                ("detail", tr("map_nav_detail")),
                ("recenter", tr("map_nav_recenter")),
                ("routes", tr("map_nav_routes")),
                ("back", tr("back_to_main")),
            ],
        )

        if sub == "detail":
            loc = _choose_location(visible_locs, ctx)
            if loc is not None:
                _show_detail_for_location(world, info, loc, ctx=ctx)

        elif sub == "routes":
            loc = _choose_connected_location(world, info, center_loc, ctx)
            if loc is not None:
                _show_detail_for_location(world, info, loc, ctx=ctx)

        elif sub == "recenter":
            loc = _choose_location(visible_locs, ctx)
            if loc is not None:
                center_loc = loc
        else:
            break


def _resolved_atlas_mode(atlas_mode: str, out: Any) -> str:
    if atlas_mode != "auto":
        return atlas_mode
    width = 80
    try:
        width = int(out.get_terminal_width())
    except Exception:
        width = shutil.get_terminal_size(fallback=(80, 24)).columns
    if width < 56:
        return "minimal"
    if width < 72:
        return "compact"
    return "wide"


def _render_atlas_text(info: Any, render_mode: str) -> str:
    from .atlas_renderer import (
        render_atlas_compact,
        render_atlas_minimal,
        render_atlas_overview,
    )

    if render_mode == "compact":
        return render_atlas_compact(info)
    if render_mode == "minimal":
        return render_atlas_minimal(info)
    return render_atlas_overview(info)


def _print_atlas_site_list(info: Any, ctx: UIContext) -> list[tuple[str, str]]:
    from .atlas_renderer import _overlay_suffix, atlas_labeled_sites

    labeled = atlas_labeled_sites(info)
    ctx.out.print_line()
    ctx.out.print_heading(f"  {tr('atlas_site_list')}:")
    for i, (loc_id, name) in enumerate(labeled, 1):
        cell = next(
            (candidate for candidate in info.cells.values() if candidate.location_id == loc_id),
            None,
        )
        overlay = ""
        if cell:
            ov = _overlay_suffix(cell)
            overlay = f" [{ov}]" if ov else ""
        ctx.out.print_line(f"    {i:>2}. {name}{overlay}")
    return labeled


def _print_map_legend(ctx: UIContext) -> None:
    out = ctx.out
    out.print_line()
    out.print_heading(f"  {tr('map_semantic_legend_title')}")
    out.print_error(f"    !  {tr('map_legend_danger_high')}")
    out.print_warning(f"    $  {tr('map_legend_traffic_high')}")
    out.print_highlighted(f"    ?  {tr('map_legend_rumor_high')}")
    for glyph, key in (("m", "memorial"), ("a", "alias"), ("c", "control")):
        out.print_dim(f"    {glyph}  {tr('map_legend_' + key)}")
    out.print_dim(f"  {tr('map_nav_keys_hint')}")
    out.print_line()


def _all_locations(world: World) -> list[Any]:
    return sorted(world.grid.values(), key=lambda loc: loc.canonical_name)


def _choose_from_all_locations(world: World, ctx: UIContext) -> Any | None:
    locations = _all_locations(world)
    ctx.out.print_line()
    for i, loc in enumerate(locations, 1):
        ctx.out.print_line(f"  {i}. {loc.canonical_name} ({tr_term(loc.region_type)})")
    return _choose_location(locations, ctx)


def _jump_to_atlas_site(world: World, info: Any, sites: list[tuple[str, str]], ctx: UIContext) -> None:
    idx = _get_numeric_choice(f"  {tr('enter_location_number')}", len(sites), ctx=ctx)
    if idx is not None:
        loc = world.get_location_by_id(sites[idx][0])
        if loc is not None:
            _region_drill_loop(world, info, loc, ctx=ctx)


def _show_world_map(sim: Any, ctx: UIContext | None = None) -> None:
    """Three-layer map navigation: overview -> region -> detail."""
    from .atlas_renderer import atlas_sites
    from .map_renderer import build_map_info

    ctx = _default_ctx(ctx)
    out = ctx.out
    inp = ctx.inp
    world = sim.world
    info = build_map_info(world)
    atlas_mode = "auto"

    while True:
        out.print_line()
        render_mode = _resolved_atlas_mode(atlas_mode, out)
        atlas_text = _render_atlas_text(info, render_mode)

        panel_title = f"{tr('world_map')} ({tr('atlas_mode_' + render_mode)})"
        out.print_panel(panel_title, atlas_text)
        # Minimal already displays the full numbered list. Do not present a
        # second list based on which names happen to fit the wide projection.
        labeled = atlas_sites(info) if render_mode == "minimal" else _print_atlas_site_list(info, ctx)
        _print_map_legend(ctx)

        action = ctx.choose_key(
            tr("map_nav_prompt"),
            [
                ("select", tr("map_nav_select")),
                ("cue", tr("map_nav_cues")),
                ("region", tr("map_nav_region")),
                ("detail", tr("map_nav_detail")),
                ("mode", tr("map_nav_mode")),
                ("legacy", tr("map_nav_legacy")),
                ("back", tr("back_to_main")),
            ],
        )

        if action == "select":
            _jump_to_atlas_site(world, info, labeled, ctx)

        elif action == "cue":
            loc = _choose_location_by_local_cue(world, info, ctx)
            if loc is not None:
                _region_drill_loop(world, info, loc, ctx=ctx)

        elif action == "region":
            center_loc = _choose_from_all_locations(world, ctx)
            if center_loc is not None:
                _region_drill_loop(world, info, center_loc, ctx=ctx)

        elif action == "detail":
            loc = _choose_from_all_locations(world, ctx)
            if loc is not None:
                _show_detail_for_location(world, info, loc, ctx=ctx)

        elif action == "mode":
            atlas_mode = ctx.choose_key(
                tr("atlas_mode_prompt"),
                [
                    ("auto", tr("atlas_mode_auto")),
                    ("wide", tr("atlas_mode_wide")),
                    ("compact", tr("atlas_mode_compact")),
                    ("minimal", tr("atlas_mode_minimal")),
                ],
            )

        elif action == "legacy":
            out.print_line()
            from .map_renderer import render_map_ascii
            out.print_line(render_map_ascii(info))
            inp.pause()

        else:
            break
