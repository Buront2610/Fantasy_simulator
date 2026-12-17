"""Connectivity of a snapshot of explicit, bidirectional travel routes."""

from __future__ import annotations

from functools import lru_cache
from typing import Iterable

from ..terrain import RouteEdge


OpenLinks = tuple[tuple[str, str, str], ...]


def open_links(routes: Iterable[RouteEdge]) -> OpenLinks:
    """Changes to blocked flags and endpoints invalidate the cache by value."""
    return tuple((edge.route_id, edge.from_site_id, edge.to_site_id) for edge in routes if not edge.blocked)


@lru_cache(maxsize=128)
def has_path(links: OpenLinks, start: str, goal: str, *, exclude: str | None = None) -> bool:
    """Ignore travel cost; parallel roads remain usable when one closes."""
    graph: dict[str, set[str]] = {}
    for route_id, left, right in links:
        if route_id != exclude:
            graph.setdefault(left, set()).add(right)
            graph.setdefault(right, set()).add(left)
    seen = {start}
    pending = [start]
    while pending:
        site = pending.pop()
        if site == goal:
            return True
        neighbors = graph.get(site, set()) - seen
        seen.update(neighbors)
        pending.extend(neighbors)
    return False


def route_change_candidates(routes: list[RouteEdge]) -> tuple[list[RouteEdge], list[RouteEdge]]:
    """Prefer reconnecting components. Never remove their last open link."""
    links = open_links(routes)
    blocked = [route for route in routes if route.blocked]
    reconnect = [route for route in blocked if not has_path(links, route.from_site_id, route.to_site_id)]
    if reconnect:
        return reconnect, []
    closable = [
        route for route in routes
        if not route.blocked and has_path(links, route.from_site_id, route.to_site_id, exclude=route.route_id)
    ]
    return blocked, closable
