"""Site marker, overlay, and label placement for atlas canvases."""

from __future__ import annotations

from typing import Dict, List, Set, Tuple, TYPE_CHECKING

from ..world_map.display_width import display_width, fit_display_width
from .atlas_palette import _ROUTE_STATUS_GLYPHS

if TYPE_CHECKING:
    from .map_renderer import MapCellInfo, MapRenderInfo


# Generic cells keep the legacy traffic markers.  Cells built through the
# production map pipeline get a shared visual profile marker instead.
_TRAFFIC_SITE_MARKERS: Dict[str, str] = {"high": "O", "medium": "@", "low": "o"}
_SITE_MARKER = "@"


def _site_marker(cell: "MapCellInfo") -> str:
    profile = getattr(cell, "visual_profile", None)
    if getattr(profile, "archetype", "generic") == "generic":
        return _TRAFFIC_SITE_MARKERS.get(cell.traffic_band, _SITE_MARKER)
    marker = getattr(profile, "world_marker_primary", "") or ""
    if marker:
        return marker[0]
    return _SITE_MARKER


def _overlay_suffix(cell: "MapCellInfo") -> str:
    """Compact overlay markers for a site cell.

    Markers: ``!`` high danger, ``$`` high traffic, ``?`` high rumor,
    ``m`` memorial, ``a`` alias, ``+`` recent death, ``w`` world change.
    """
    parts: List[str] = []
    if cell.danger_band == "high":
        parts.append("!")
    if cell.traffic_band == "high":
        parts.append("$")
    if cell.rumor_heat_band == "high":
        parts.append("?")
    if cell.has_memorial:
        parts.append("m")
    if cell.has_alias:
        parts.append("a")
    if cell.recent_death_site:
        parts.append("+")
    if cell.recent_world_change_count:
        parts.append("w")
    return "".join(parts)


def _label_slots(label: str) -> list[str]:
    """Project a name to canvas columns, including fullwidth characters."""
    slots: list[str] = []
    start = 0
    for char in label:
        width = display_width(char)
        if width:
            start = len(slots)
            slots.extend([char] + [""] * (width - 1))
        elif slots:
            slots[start] += char
    return slots


def _protected_slots(
    canvas: List[List[str]],
    positions: Dict[str, Tuple[int, int]],
    w: int,
    h: int,
) -> Set[Tuple[int, int]]:
    # Names and rumor halos may shift; road status and sites must not disappear.
    sites = {(ax, ay) for ax, ay in positions.values() if 0 <= ay < h and 0 <= ax < w}
    status = {
        (x, y)
        for y, row in enumerate(canvas)
        for x, glyph in enumerate(row)
        if glyph in _ROUTE_STATUS_GLYPHS
    }
    return sites | status


def _place_labels(
    canvas: List[List[str]],
    info: "MapRenderInfo",
    site_atlas: Dict[str, Tuple[int, int]],
    w: int,
    h: int,
    *,
    place_names: bool = True,
) -> Set[str]:
    """Place site markers and name labels on the canvas.

    Site marker glyph follows the shared place visual profile.  High-rumor
    sites get a ``?`` halo in unoccupied adjacent cells.
    """
    occupied = _protected_slots(canvas, site_atlas, w, h)
    labeled_ids: Set[str] = set()

    cells_sorted = sorted(
        info.cells.values(),
        key=lambda c: (-c.site_importance, c.canonical_name, c.location_id),
    )

    for cell in cells_sorted:
        pos = site_atlas.get(cell.location_id)
        if not pos:
            continue
        ax, ay = pos

        marker = _site_marker(cell)
        if 0 <= ay < h and 0 <= ax < w:
            canvas[ay][ax] = marker

        if not place_names:
            continue

        name = fit_display_width(cell.canonical_name, 14, suffix=".").rstrip()
        ov = _overlay_suffix(cell)
        label = _label_slots(f"{name}[{ov}]" if ov else name)

        candidates = [
            (ax + 1, ay),
            (ax - len(label), ay),
            (ax + 1, ay + 1),
            (ax + 1, ay - 1),
        ]
        for lx, ly in candidates:
            if lx < 0 or ly < 0 or ly >= h or lx + len(label) > w:
                continue
            if any((lx + i, ly) in occupied for i in range(len(label))):
                continue
            for i, ch in enumerate(label):
                canvas[ly][lx + i] = ch
                occupied.add((lx + i, ly))
            labeled_ids.add(cell.location_id)
            break

    for cell in info.cells.values():
        if cell.rumor_heat_band != "high":
            continue
        pos = site_atlas.get(cell.location_id)
        if not pos:
            continue
        ax, ay = pos
        for dy2, dx2 in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = ax + dx2, ay + dy2
            if 0 <= ny < h and 0 <= nx < w and (nx, ny) not in occupied:
                canvas[ny][nx] = "?"
                occupied.add((nx, ny))

    return labeled_ids
