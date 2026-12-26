"""Structural protocols for small world helper modules."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, List, Protocol

if TYPE_CHECKING:
    from ..terrain import AtlasLayout, RouteEdge, Site, TerrainMap
    from ..world_event.models import WorldEventRecord


class MutableEventLogWorld(Protocol):
    """World attributes needed by the event-log facade."""

    MAX_EVENT_LOG: int

    @property
    def event_records(self) -> Sequence[WorldEventRecord]: ...


class TopologyRuntimeWorld(Protocol):
    """World attributes needed when applying reconstructed topology state."""

    terrain_map: TerrainMap | None
    sites: List[Site]
    routes: Iterable[RouteEdge]
    _route_graph_explicit: bool
    atlas_layout: AtlasLayout | None

    def _rebuild_site_index(self) -> None: ...

    def _rebuild_route_index(self) -> None: ...


class RouteIndexChangeHandler(Protocol):
    """Callback used by observable route collections."""

    def __call__(self) -> None: ...
