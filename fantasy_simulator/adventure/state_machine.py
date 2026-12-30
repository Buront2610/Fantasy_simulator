"""State progression for active adventure runs."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any, Type

from .choices import AdventureChoiceResolver
from .constants import (
    CHOICE_PRESS_ON,
    CHOICE_PROCEED_CAUTIOUSLY,
    CHOICE_RETREAT,
)
from .hazards import (
    resolve_critical_hazard,
    resolve_hazard_band,
)
from .policy import AdventurePolicyEngine, hazard_threshold
from .rescue import perform_rescue
from .roadwork import is_local_repair
from .archive import consult_archive
from .excavation import excavate_on_site
from .protocols import AdventureRunLike
from .roles import capability
from .search import check_supply_at_site, search_site
from .cargo import complete_cargo_return, deliver_cargo
from .results import AdventureFactKind, AdventureStepResult, step_fact_result
from ..character_model.death_resolution import mark_character_dead
from ..i18n import tr, tr_term

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World


def _scholar_return(run: AdventureRunLike, destination: str) -> tuple[AdventureFactKind, str, str] | None:
    goal = run.objective
    if not goal or goal.status != "completed":
        return None
    if goal.excavation_id:
        text = tr("events.excavation_returned.summary", name=run.character_name, destination=destination)
        return "excavation_returned", "summary_excavation_returned", text
    if goal.purpose == "study":
        key = "summary_estate_returned" if goal.study_estate else "summary_adventure_study_returned"
        if goal.study_volume:
            key = "summary_manuscript_returned"
        return "adventure_study_returned", key, tr(key, name=run.character_name, destination=destination)
    return None


def _finish_at_destination(world: "World", run: AdventureRunLike,
                           hazard: AdventureStepResult | None) -> AdventureStepResult | None:
    """An unharmed party can hand over the cargo or treat the patient before leaving."""
    if hazard is not None and hazard.facts[0].kind != "adventure_encounter":
        return hazard
    work = (deliver_cargo(world, run) or perform_rescue(world, run) or consult_archive(world, run)
            or excavate_on_site(world, run))
    if work is None or hazard is None:
        return work or hazard
    return AdventureStepResult(
        work.adventure_id, work.new_state, hazard.facts + work.facts, hazard.summaries + work.summaries,
    )


def _most_urgent_member(world: "World", run: AdventureRunLike, leader: "Character") -> "Character":
    """Treatment or deterioration on the road can supersede the run's injury report."""
    members = [world.get_character_by_id(member_id) for member_id in run.member_ids]
    current = [member for member in members if member is not None] or [leader]
    health_order = {"none": 0, "injured": 1, "serious": 2, "dying": 3}
    return min(current, key=lambda m: (m.alive, -health_order[m.injury_status], m.char_id))


class AdventureStateMachine:
    def __init__(self, run: AdventureRunLike, choice_cls: Type[Any]) -> None:
        self.run = run
        self.choice_cls = choice_cls
        self.policy = AdventurePolicyEngine(run)

    def step(self, character: "Character", world: "World", rng: Any = random) -> AdventureStepResult:
        if self.run.is_resolved:
            return AdventureStepResult(self.run.adventure_id, self.run.state)

        if self.run.state == "waiting_for_choice":
            return AdventureChoiceResolver(self.run).resolve(world, character, automatic=True)

        destination_name = world.location_name(self.run.destination)
        origin_name = world.location_name(self.run.origin)

        empty = check_supply_at_site(world, self.run, destination_name)
        if empty:
            return empty
        if self.run.state == "traveling":
            return self._step_traveling(world, rng, destination_name, origin_name)
        if self.run.state == "exploring":
            result = self._step_exploring(character, world, rng, destination_name, origin_name)
            if self.run.schedule is not None:
                self.run.schedule.segment_mode = (
                    self.run.objective.pace if self.run.objective is not None else "standard"
                )
            return result
        if self.run.state == "returning":
            return self._step_returning(character, world, destination_name, origin_name)
        return AdventureStepResult(self.run.adventure_id, self.run.state)

    def _step_traveling(
        self,
        world: "World",
        rng: Any,
        destination_name: str,
        origin_name: str,
    ) -> AdventureStepResult:
        self.run.steps_taken += 1
        local = is_local_repair(self.run)
        params = {"name": self.run.character_name, "destination": destination_name}
        # A study can cite an actual arrival as evidence of a reader's knowledge of an approach.
        at_home = self.run.origin == self.run.destination
        if at_home:
            ready = "local_repair_ready" if local else "adventure_prepared"
            key = f"summary_{ready}"
            summary = detail = tr(f"events.{ready}.summary", **params)
        else:
            key = "summary_adventure_arrived"
            summary = tr(key, **params)
            detail = tr("detail_adventure_arrived", origin=origin_name, **params)
        self.run._record(summary, detail)
        goal = self.run.objective
        if (goal and (goal.sought_asset or goal.excavation_id)) or rng.random() < 0.35:
            self.run.pending_choice = self.choice_cls(
                prompt=tr("repair.local_prompt" if local else "choice_dangerous_approach", **params),
                options=[CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY, CHOICE_RETREAT],
                default_option=self.policy.default_option_for_context("approach"),
                context="approach",
            )
            self.run.state = "waiting_for_choice"
            self.run.detail_log.append(self.run.pending_choice.prompt if at_home else
                                       tr("detail_paused_at_entrance", name=self.run.character_name))
        else:
            self.run.state = "exploring"
        return step_fact_result(self.run, "adventure_prepared" if at_home else "adventure_arrived",
                                key, params, severity=2)

    def _step_exploring(
        self,
        character: "Character",
        world: "World",
        rng: Any,
        destination_name: str,
        origin_name: str,
    ) -> AdventureStepResult:
        self.run.steps_taken += 1
        members = self.policy.party_members(world) or [character]

        if (self.run.is_party or self.run.objective is not None) and self.policy.should_auto_retreat(members):
            self.run.state = "returning"
            summary = tr("summary_party_retreated_auto", name=self.run.character_name, destination=destination_name)
            detail = tr("detail_party_retreated_auto", name=self.run.character_name, destination=destination_name)
            self.run._record(summary, detail)
            return step_fact_result(self.run, "adventure_retreat_started", "summary_party_retreated_auto",
                                    {"name": self.run.character_name, "destination": destination_name})

        if self.run.is_party and self.run.schedule is None:
            self.policy.tick_supply(rng)

        injury_chance = self.policy.compute_injury_chance(members)
        hazard_chance = hazard_threshold(injury_chance)
        roll = rng.random()
        injured_member = character
        if self.run.objective is not None:
            holder = capability(members, "frontline").holder_id
            injured_member = next((member for member in members if member.char_id == holder), character)
        elif self.run.is_party and members:
            injured_member = rng.choice(members)

        hazard = None
        if roll < injury_chance:
            hazard = resolve_hazard_band(self.run, injured_member, character, world, rng, destination_name)
        elif roll < hazard_chance:
            hazard = resolve_critical_hazard(self.run, injured_member, world, rng, destination_name)
        result = _finish_at_destination(world, self.run, hazard)
        if result is not None:
            return result

        return search_site(world, self.run, members, rng, destination_name, self.choice_cls)

    def _step_returning(
        self,
        character: "Character",
        world: "World",
        destination_name: str,
        origin_name: str,
    ) -> AdventureStepResult:
        cargo_return = complete_cargo_return(world, self.run, character)
        if cargo_return is not None:
            return cargo_return
        self.run.steps_taken += 1
        self.run.state = "resolved"
        self.run.resolution_year = world.year
        history_target = character
        kind: AdventureFactKind
        kind, summary_key, severity = "adventure_death", "summary_adventure_died", 5
        injured_member = _most_urgent_member(world, self.run, character)
        self.run.injury_status = injured_member.injury_status
        self.run.injury_member_id = injured_member.char_id if injured_member.injury_status != "none" else None
        if self.run.outcome != "death":
            if not injured_member.alive:
                mark_character_dead(injured_member, world)
                self.run.outcome = "death"
                kind, summary_key, severity = "adventure_death", "summary_adventure_died", 5
                self.run.death_member_id = injured_member.char_id
                summary = tr("summary_adventure_died", name=injured_member.name, destination=destination_name)
                detail = tr("detail_adventure_died", name=injured_member.name, destination=destination_name)
                history_target = injured_member
            elif self.run.injury_status != "none":
                self.run.outcome = "injury"
                kind, summary_key, severity = "adventure_returned_injured", "summary_returned_injured", 3
                summary = tr("summary_returned_injured", name=injured_member.name, destination=destination_name)
                detail = tr("detail_returned_injured", name=injured_member.name, origin=origin_name)
                history_target = injured_member
            elif report := _scholar_return(self.run, destination_name):
                self.run.outcome = "safe_return"
                kind, summary_key, summary = report
                detail, severity = summary, 2
            elif self.run.loot_summary:
                self.run.outcome = "safe_return"
                kind, summary_key, severity = "adventure_returned", "summary_returned_safely", 2
                summary = tr(
                    "summary_returned_safely",
                    name=self.run.character_name,
                    destination=destination_name,
                    loot=tr_term(self.run.loot_summary[-1]),
                )
                detail = tr(
                    "detail_returned_safely",
                    name=self.run.character_name,
                    origin=origin_name,
                    items=", ".join(tr_term(item) for item in self.run.loot_summary),
                )
            else:
                self.run.outcome = "retreat"
                kind, summary_key, severity = "adventure_retreated", "summary_retreated_safely", 1
                summary = tr("summary_retreated_safely", name=self.run.character_name, destination=destination_name)
                detail = tr("detail_retreated_safely", name=self.run.character_name, origin=origin_name)
            if is_local_repair(self.run) and self.run.outcome in ("injury", "retreat"):
                kind = "adventure_work_ended"
                summary_key = f"summary_local_repair_{self.run.outcome}"
                summary = detail = tr(f"events.local_repair_{self.run.outcome}.summary", name=history_target.name)
            self.run._record(summary, detail)
        character.active_adventure_id = None
        self.run._clear_member_adventures(world)
        history_target.add_history(tr("history_adventure_detail", year=world.year, detail=self.run.detail_log[-1]))
        return step_fact_result(
            self.run, kind, summary_key,
            {"name": history_target.name, "destination": destination_name,
             "loot": tr_term(self.run.loot_summary[-1]) if self.run.loot_summary else "",
             "loot_key": self.run.loot_summary[-1] if self.run.loot_summary else None,
             "injury_status": self.run.injury_status},
            actor_id=history_target.char_id,
            location_id=self.run.destination if kind == "adventure_death" else self.run.origin, severity=severity,
        )
