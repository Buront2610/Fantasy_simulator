"""Check the same event evidence when reading or writing a world, with or without its roster."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..adventure.road_search import validate_road_searches
from ..assets.persistence import validate_asset_references
from ..chronicles.writing import validate_tablets
from ..world_arc.evidence import validate_world_arcs
from ..world_language.practice import validate_conversations
from ..world_language.studies import validate_studies

if TYPE_CHECKING:
    from ..world import World


def validate_world_evidence(world: World, *, characters: bool, restoring: bool = False) -> None:
    """The simulator supplies characters separately. The standalone world still owns all receipts."""
    records = {record.record_id: record for record in world.event_records}
    validate_world_arcs(world, records)
    validate_asset_references(world, records, characters=characters)
    if (any(record.kind in ("inscription_studied", "archive_consulted")
            or "archive" in record.render_params for record in records.values())
            or any(run.objective and run.objective.purpose == "study"
                   for run in (*world.active_adventures, *world.completed_adventures))):
        validate_studies(world, records, characters=characters)
    validate_tablets(world, characters=characters, restoring=restoring)
    validate_conversations(world, characters=characters)
    validate_road_searches(world, records)
