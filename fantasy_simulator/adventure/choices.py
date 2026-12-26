"""Pending choice resolution for adventures."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

from .constants import (
    CHOICE_PRESS_ON,
    CHOICE_PROCEED_CAUTIOUSLY,
    CHOICE_RETREAT,
    CHOICE_WITHDRAW,
)
from .policy import AdventurePolicyEngine
from .protocols import AdventureRunLike
from .results import AdventureStepResult, step_fact_result
from ..i18n import tr

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World


def segment_mode(option: str) -> str:
    return {CHOICE_PROCEED_CAUTIOUSLY: "cautious", CHOICE_PRESS_ON: "swift"}.get(option, "standard")


def default_reason_key(run: AdventureRunLike) -> str:
    """Explain the actual stored order, including defaults inherited from older saves."""
    pending = run.pending_choice
    if pending is None or pending.context not in ("approach", "depth"):
        return "choice.basis_saved"
    if pending.default_option != AdventurePolicyEngine(run).default_option_for_context(pending.context):
        return "choice.basis_saved"
    if run.objective is None:
        return f"policy_{run.policy}"
    if pending.context == "depth":
        return "choice.basis_depth"
    return f"choice.basis_{run.objective.pace}"


class AdventureChoiceResolver:
    def __init__(self, run: AdventureRunLike) -> None:
        self.run = run

    def resolve(
        self,
        world: "World",
        character: "Character",
        option: Optional[str] = None,
        *,
        automatic: bool = False,
    ) -> AdventureStepResult:
        pending = self.run.pending_choice
        if pending is None:
            return AdventureStepResult(self.run.adventure_id, self.run.state)
        chosen = pending.default_option if option is None else option
        if chosen not in pending.options:
            raise ValueError("Unknown adventure choice")
        reason_key = default_reason_key(self.run)
        delegated = option is None and not automatic
        pending.selected_option = chosen
        if self.run.schedule is not None:
            self.run.schedule.segment_mode = segment_mode(chosen)

        params: dict[str, Any] = {
            "name": self.run.character_name, "choice": tr(f"choice_{chosen}"),
            "choice_key": f"choice_{chosen}", "selected_option": chosen, "choice_context": pending.context,
            "default_option": pending.default_option, "default_reason_key": reason_key,
        }
        self.run.pending_choice = None
        self.run.revision += 1
        withdrawing = chosen in (CHOICE_RETREAT, CHOICE_WITHDRAW)
        if not automatic:
            params["player_action"] = True
        if delegated:
            params.update(delegated=True, reason_key=reason_key, reason=tr(reason_key))
        detail_key = "detail_choice_delegated" if delegated else "detail_choice_made"
        self.run.detail_log.append(tr(detail_key, **params))
        self._apply_effect(world, chosen, pending.context, withdrawing)
        key = "summary_choice_withdraw" if withdrawing and not delegated else detail_key
        return step_fact_result(self.run, "adventure_choice", key, params, show_summary=withdrawing)

    def _apply_effect(self, world: "World", chosen: str, context: str, withdrawing: bool) -> None:
        if withdrawing:
            self.run.state = "returning"
            self.run.summary_log.append(tr("summary_choice_withdraw", name=self.run.character_name))
            self.run.detail_log.append(tr("detail_choice_withdraw", name=self.run.character_name))
            return
        self.run.state = "exploring"
        if context == "approach" and chosen == CHOICE_PROCEED_CAUTIOUSLY:
            key = "detail_choice_cautious"
        elif context in ("approach", "depth") and chosen == CHOICE_PRESS_ON:
            key = "detail_choice_press_on"
        else:
            return
        destination = world.location_name(self.run.destination)
        self.run.detail_log.append(tr(key, name=self.run.character_name, destination=destination))
