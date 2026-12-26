"""Read civilization score facts consistently during replay and location updates."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import WorldEventRecord


def _score(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("world score values must be integers")
    return min(100, max(0, value))


def world_score_changes(record: WorldEventRecord) -> dict[str, tuple[int | None, int]]:
    """Return (previous, current) per score. A legacy record may only give the current value."""
    if record.kind != "civilization_phase_drifted":
        return {}
    if not isinstance(record.impacts, list) or any(not isinstance(item, dict) for item in record.impacts):
        raise ValueError("world score impacts must be a list of objects")
    impacts = [
        impact for impact in record.impacts
        if impact.get("target_type") == "world" and impact.get("target_id") == "world_scores"
    ]
    # Never fill gaps in a real update from a stale rendering of that same record.
    rows = impacts or record.render_params.get("score_changes", [])
    if not isinstance(rows, list):
        raise ValueError("world score changes must be a list")
    changes: dict[str, tuple[int | None, int]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("world score change must be an object")
        key = row.get("attribute" if impacts else "score_key")
        if not isinstance(key, str) or not key.strip() or key in changes:
            raise ValueError("world score change requires a unique non-empty score key")
        old = _score(row["old_value"]) if "old_value" in row else None
        changes[key] = old, _score(row.get("new_value"))
    return changes
