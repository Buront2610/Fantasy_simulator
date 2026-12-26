"""Present retained adventure notes without repeating a legacy injury contradiction."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

from ..i18n import tr, tr_for_locale
from .roadwork import is_local_repair

if TYPE_CHECKING:
    from ..world_event.models import WorldEventRecord
    from . import AdventureRun


def adventure_status(run: Any, *, include_outcome: bool = True) -> str:
    """Describe the same scheduled states without inventing travel at a worksite."""
    outcome = getattr(run, "outcome", None) if include_outcome else None
    key = f"outcome_{outcome}" if outcome else f"state_{run.state}"
    if is_local_repair(run):
        key = {
            "state_traveling": "repair.preparing", "state_exploring": "repair.working",
            "state_returning": "repair.cleanup", "outcome_safe_return": "repair.done",
            "outcome_retreat": "repair.stopped", "outcome_injury": "repair.injured",
        }.get(key, key)
    return tr(key)


def local_worksite(world: Any, run: Any) -> str:
    if not is_local_repair(run):
        return ""
    return tr("repair.worksite", site=world.location_name(run.origin),
              other=world.location_name(run.objective.cargo.repair.other_end))


def display_detail_log(run: AdventureRun, lookup: Callable[[str], WorldEventRecord | None]) -> list[str]:
    """Correct old wording only with its matching recorded encounter; do not edit saves."""
    corrections = dict(_legacy_unharmed_notes(run, lookup))
    return [_rewrite_note(line, corrections) for line in run.detail_log]


def _legacy_unharmed_notes(
    run: AdventureRun, lookup: Callable[[str], WorldEventRecord | None],
) -> Iterator[tuple[str, str]]:
    for event_id in run.related_event_ids:
        fields = _unharmed_combat_fields(lookup(event_id), run.adventure_id)
        if fields is None:
            continue
        name, destination, hazard, rounds = fields
        for locale in ("ja", "en"):
            summary = tr_for_locale(locale, "summary_adventure_hazard_unharmed", name=name, destination=destination)
            legacy = tr_for_locale(locale, "detail_adventure_hazard_combat", name=name, destination=destination,
                                   hazard=hazard, rounds=rounds)
            corrected = tr_for_locale(locale, "detail_adventure_hazard_fought", hazard=hazard, rounds=rounds)
            yield f"{summary} {legacy}", f"{summary} {corrected}"


def _unharmed_combat_fields(
    record: WorldEventRecord | None, adventure_id: str,
) -> tuple[str, str, str, int] | None:
    if record is None or record.kind != "adventure_encounter":
        return None
    if record.summary_key != "events.adventure_hazard_unharmed.summary":
        return None
    fields = record.render_params
    injury = fields.get("injury_status")
    if fields.get("adventure_id") != adventure_id or not isinstance(injury, str):
        return None
    if injury != fields.get("previous_injury"):
        return None
    name, destination, hazard, rounds = (
        fields.get("name"), fields.get("destination"), fields.get("hazard_name"), fields.get("combat_rounds"),
    )
    if not isinstance(name, str) or not isinstance(destination, str) or not isinstance(hazard, str):
        return None
    if not all((name, destination, hazard)) or not isinstance(rounds, int):
        return None
    return name, destination, hazard, rounds


def _rewrite_note(line: str, corrections: dict[str, str]) -> str:
    for original, corrected in corrections.items():
        if line == original or line.startswith(original + " "):
            return corrected + line[len(original):]
    return line
