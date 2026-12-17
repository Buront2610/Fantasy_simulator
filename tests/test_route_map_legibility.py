"""Route status must survive projection, overlays and localization."""

from dataclasses import replace

import pytest

from fantasy_simulator.grey_pass import act, new_game, roads, views
from fantasy_simulator.grey_pass.model import BRIDGE
from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.ui.atlas_canvas import _ATLAS_H, _ATLAS_W, _build_atlas_base_canvas, _build_atlas_canvas
from fantasy_simulator.ui.atlas_geometry import _bresenham
from fantasy_simulator.ui.atlas_labels import _place_labels
from fantasy_simulator.ui.atlas_renderer import render_atlas_compact, render_atlas_minimal, render_atlas_overview
from fantasy_simulator.ui.atlas_routes import _draw_routes
from fantasy_simulator.world import World
from fantasy_simulator.world_map.display_width import display_width
from fantasy_simulator.world_map.view_models import MapRenderInfo, RouteRenderInfo, build_map_info


def _fixture():
    info = build_map_info(World())
    for cell in info.cells.values():
        if cell.location_id == "loc_silverbrook":
            cell.traffic_band = "low"
            cell.recent_world_change_count = 1
    return info


def _set_route_statuses(info):
    edits = {"route_014": {"blocked": True}, "route_006": {"route_type": "sea_lane"}}
    info.routes = [replace(route, **edits.get(route.route_id, {})) for route in info.routes]
    return info


@pytest.mark.parametrize("width,height", [(_ATLAS_W, _ATLAS_H), (40, 16)])
def test_silverbrook_route_closure_survives_atlas_site_label(width, height):
    info = _set_route_statuses(_fixture())
    base, positions = _build_atlas_base_canvas(info, width, height)
    a, b = [positions[site] for site in ["loc_silverbrook", "loc_goblin_warrens"]]
    interior = _bresenham(*a, *b)[1:-1]
    assert len(interior) == (14 if width == _ATLAS_W else 7)
    assert all(base[y][x] == "x" for x, y in interior)

    _place_labels(base, info, positions, width, height, place_names=width == _ATLAS_W)
    assert all(base[y][x] == "x" for x, y in interior)
    if width == _ATLAS_W:
        assert base == _build_atlas_canvas(info)
        assert "Silverbrook[w]" in "\n".join("".join(row) for row in base)


def test_route_crossing_prefers_closure_then_sea_over_ordinary_route():
    sea = RouteRenderInfo("sea", "navy", "coast", "sea_lane")
    road = RouteRenderInfo("road", "north", "south", "road")
    blocked = RouteRenderInfo("closed", "east", "west", "road", True)
    positions = {
        "navy": (0, 0), "coast": (6, 6), "north": (3, 0),
        "south": (3, 6), "east": (0, 3), "west": (6, 3),
    }
    for ordered in ([road, sea, blocked], [blocked, sea, road]):
        info = MapRenderInfo("Crossing", 1, 7, 7, routes=ordered)
        canvas = [["~"] * 7 for _ in range(7)]
        _draw_routes(canvas, info, positions, 7, 7)
        assert canvas[3][3] == "x"
        assert canvas[2][2] == "#"
        assert canvas[2][3] == "|"
    for ordered in ([sea, road], [road, sea]):
        info = MapRenderInfo("Crossing", 1, 7, 7, routes=ordered)
        canvas = [["~"] * 7 for _ in range(7)]
        _draw_routes(canvas, info, positions, 7, 7)
        assert canvas[3][3] == "#"


@pytest.mark.parametrize(("locale", "blocked", "sea"), [("en", "Blocked", "Sea Lane"), ("ja", "通行止め", "海路")])
def test_map_status_legends_bilingual_and_width_bounded(locale, blocked, sea):
    info = _set_route_statuses(_fixture())
    original = get_locale()
    try:
        set_locale(locale)
        for render, width in ((render_atlas_overview, 72), (render_atlas_compact, 42)):
            output = render(info)
            assert f"x={blocked}" in output
            assert f"#={sea}" in output
            assert max(map(display_width, output.splitlines())) <= width
        minimal = render_atlas_minimal(info)
        assert f"x={blocked}: 1" in minimal
        assert f"#={sea}: 1" in minimal
    finally:
        set_locale(original)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_grey_pass_route_sketch_tracks_actual_legs_without_disclosing_old_akar(locale):
    original = get_locale()
    try:
        set_locale(locale)
        state = new_game()
        before = state.to_dict()
        initial = views.map_lines(state)
        assert all(display_width(line) <= 35 for line in initial[:10])
        assert "×" in initial[4]
        assert [roads.days([leg]) for leg in roads.detour_legs(state)] == [8, 4, 4]
        assert all(str(days) in row for days, row in zip((8, 4, 4), initial[5:8]))
        current = "今の Akar" if locale == "ja" else "Current Akar"
        unknown = "未確認" if locale == "ja" else "unlocated"
        assert current in initial[8]
        assert unknown in initial[10]
        assert state.to_dict() == before

        # The map reads leg costs; an in-memory cost perturbation is not a new map.
        state.routes[roads.detour_legs(state)[0].route_id].distance += 1
        assert "16" in views.map_lines(state)[5]
    finally:
        set_locale(original)


def test_grey_pass_route_sketch_flips_after_real_repair_without_rewriting_in_flight_trip():
    state = new_game()
    for action in "pledge elder wait rub wait survey wait freight repair wait".split():
        act(state, action)
    assert not state.routes[BRIDGE].blocked
    assert BRIDGE not in state.trips["freight"].route_ids
    before = state.to_dict()
    reopened = views.map_lines(state)
    assert "→" in reopened[4] and "×" not in reopened[4]
    assert "8" in reopened[2]
    assert state.to_dict() == before
