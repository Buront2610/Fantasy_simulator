"""Color-independent route inspection and a single atlas numbering scheme."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.ui.atlas_renderer import atlas_labeled_sites, atlas_sites
from fantasy_simulator.ui.screen_map_navigation import _choose_connected_location, _show_world_map
from fantasy_simulator.ui.ui_context import UIContext
from fantasy_simulator.world import World
from fantasy_simulator.world_map.display_width import display_width
from fantasy_simulator.world_map.view_models import build_map_info
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend


def test_minimal_atlas_can_pick_a_site_omitted_by_wide_labels():
    world = World()
    info = build_map_info(world)
    for cell in info.cells.values():
        cell.atlas_x = 20
        cell.atlas_y = 10
    sites = atlas_sites(info)
    assert len(atlas_labeled_sites(info)) < len(sites)
    out = RecordingRenderBackend()
    inp = ScriptedInputBackend(answers=[str(len(sites))], menu_keys=["select", "back"])
    with (
        patch.object(out, "get_terminal_width", return_value=36),
        patch("fantasy_simulator.ui.map_renderer.build_map_info", return_value=info),
        patch("fantasy_simulator.ui.screen_map_navigation._region_drill_loop") as drill,
    ):
        _show_world_map(SimpleNamespace(world=world), ctx=UIContext(inp=inp, out=out))
    assert drill.call_args.args[2].id == sites[-1][0]
    assert out.text.count(f"{len(sites)}. {sites[-1][1]}") == 2


@pytest.mark.parametrize("locale,closed,opened", [("en", "Blocked", "Open"), ("ja", "通行止め", "通行可")])
def test_routes_show_actual_neighbor_state_and_inspect_blocked_endpoint(locale, closed, opened):
    world = World()
    world.apply_route_blocked_change("route_014", True, month=0)
    info = build_map_info(world)
    here = world.get_location_by_id("loc_silverbrook")
    before = world.to_dict()
    out = RecordingRenderBackend()
    ctx = UIContext(inp=ScriptedInputBackend(answers=["3"]), out=out)
    old = get_locale()
    try:
        set_locale(locale)
        result = _choose_connected_location(world, info, here, ctx)
    finally:
        set_locale(old)
    assert result.id == "loc_goblin_warrens"
    row = out.lines.index("  3. Goblin Warrens")
    assert closed in out.lines[row + 1]
    assert any(opened in line for line in out.lines)
    assert max(display_width(line) for line in out.lines) <= 36
    assert world.to_dict() == before
