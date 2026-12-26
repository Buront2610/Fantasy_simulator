"""Apply scheduled time, resource limits and next-day planning on a draft only."""

from typing import Any

from ..adventure.results import AdventureStepResult, step_fact_result
from ..i18n import tr


def prepare_scheduled_step(run: Any, tick: int) -> AdventureStepResult | None:
    schedule = run.schedule
    if schedule is None:
        return None
    members = len(run.member_ids)
    schedule.settle(tick, members)
    run.supply_state = schedule.supply_state_at(tick, members)
    reason = schedule.limit_at(tick, members)
    if run.state in ("returning", "resolved") or reason is None:
        return None
    run.pending_choice = None
    run.state = "returning"
    schedule.segment_mode = "standard"
    text = tr("summary_adventure_schedule_retreat", name=run.character_name, reason=tr(f"adventure.limit_{reason}"))
    run._record(text, text)
    return step_fact_result(
        run, "adventure_retreat_started", "summary_adventure_schedule_retreat",
        {"name": run.character_name, "reason": tr(f"adventure.limit_{reason}"), "limit": reason},
        location_id=run.itinerary.current_site_id if run.itinerary is not None else None,
    )
