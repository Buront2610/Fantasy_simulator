"""Adventure progression for the Fantasy Simulator."""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from ..character_model.life_stages import require_departure
from .domain import (
    ADVENTURE_DISCOVERIES,
    ALL_POLICIES,
    ALL_RETREAT_RULES,
    CHOICE_PRESS_ON,
    CHOICE_PROCEED_CAUTIOUSLY,
    CHOICE_RETREAT,
    CHOICE_WITHDRAW,
    POLICY_ASSAULT,
    POLICY_CAUTIOUS,
    POLICY_RELIC,
    POLICY_RESCUE,
    POLICY_SWIFT,
    POLICY_TREASURE,
    RETREAT_NEVER,
    RETREAT_ON_SERIOUS,
    RETREAT_ON_SUPPLY,
    RETREAT_ON_TROPHY,
    SUPPLY_CRITICAL,
    SUPPLY_FULL,
    SUPPLY_LOW,
    AdventureChoiceResolver,
    AdventurePolicyEngine,
    AdventureSerialization,
    AdventureStateMachine,
    default_retreat_rule_for_policy,
    generate_adventure_id,
    select_party_policy,
    validate_adventure_run_payload,
)
from .results import AdventureStepFact, AdventureStepResult
from .schedule import AdventureSchedule
from .itinerary import AdventureItinerary
from .objective import AdventureObjective
from .world_pressure import adventure_world_pressure
from ..i18n import tr

if TYPE_CHECKING:
    from ..character import Character
    from ..world import World


__all__ = [
    "ADVENTURE_DISCOVERIES",
    "AdventureChoice",
    "AdventureRun",
    "AdventureStepFact",
    "AdventureStepResult",
    "ALL_POLICIES",
    "ALL_RETREAT_RULES",
    "CHOICE_PRESS_ON",
    "CHOICE_PROCEED_CAUTIOUSLY",
    "CHOICE_RETREAT",
    "CHOICE_WITHDRAW",
    "POLICY_ASSAULT",
    "POLICY_CAUTIOUS",
    "POLICY_RELIC",
    "POLICY_RESCUE",
    "POLICY_SWIFT",
    "POLICY_TREASURE",
    "RETREAT_NEVER",
    "RETREAT_ON_SERIOUS",
    "RETREAT_ON_SUPPLY",
    "RETREAT_ON_TROPHY",
    "SUPPLY_CRITICAL",
    "SUPPLY_FULL",
    "SUPPLY_LOW",
    "create_adventure_run",
    "default_retreat_rule_for_policy",
    "generate_adventure_id",
    "select_party_policy",
]


@dataclass
class AdventureChoice:
    """A single pending player-facing choice for an adventure."""

    prompt: str
    options: List[str]
    default_option: str
    context: str
    selected_option: Optional[str] = None

    def validate(self) -> None:
        allowed = (CHOICE_PRESS_ON, CHOICE_PROCEED_CAUTIOUSLY, CHOICE_RETREAT, CHOICE_WITHDRAW)
        if not isinstance(self.prompt, str) or not isinstance(self.context, str):
            raise ValueError("Invalid adventure choice prompt or context")
        if not isinstance(self.options, list) or not self.options or any(key not in allowed for key in self.options):
            raise ValueError("Invalid adventure choice options")
        if len(set(self.options)) != len(self.options) or self.default_option not in self.options:
            raise ValueError("Missing default or duplicate adventure choice")
        if self.selected_option is not None and self.selected_option not in self.options:
            raise ValueError("Invalid selected adventure choice")

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        return {
            "prompt": self.prompt,
            "options": list(self.options),
            "default_option": self.default_option,
            "context": self.context,
            "selected_option": self.selected_option,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AdventureChoice":
        if not isinstance(data, dict) or not {"prompt", "options", "default_option", "context"} <= data.keys():
            raise ValueError("Incomplete adventure choice")
        choice = cls(
            prompt=data["prompt"],
            options=data["options"],
            default_option=data["default_option"],
            context=data["context"],
            selected_option=data.get("selected_option"),
        )
        choice.validate()
        choice.options = list(choice.options)
        return choice


@dataclass
class AdventureRun:
    """Represents one ongoing adventure inside the main world simulation."""

    character_id: str
    character_name: str
    origin: str
    destination: str
    year_started: int
    adventure_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    state: str = "traveling"
    injury_status: str = "none"
    steps_taken: int = 0
    pending_choice: Optional[AdventureChoice] = None
    outcome: Optional[str] = None
    loot_summary: List[str] = field(default_factory=list)
    summary_log: List[str] = field(default_factory=list)
    detail_log: List[str] = field(default_factory=list)
    combat_logs: List[Dict[str, Any]] = field(default_factory=list)
    related_event_ids: List[str] = field(default_factory=list)
    resolution_year: Optional[int] = None
    injury_member_id: Optional[str] = None
    death_member_id: Optional[str] = None
    member_ids: List[str] = field(default_factory=list)
    party_id: Optional[str] = None
    policy: str = POLICY_CAUTIOUS
    retreat_rule: str = RETREAT_ON_SERIOUS
    supply_state: str = SUPPLY_FULL
    danger_level: int = 50
    schedule: Optional[AdventureSchedule] = None
    itinerary: Optional[AdventureItinerary] = None
    objective: Optional[AdventureObjective] = None
    revision: int = 0

    @property
    def pending_choice_id(self) -> str | None:
        """Stable through a save, distinct even when the next prompt has identical text."""
        return f"{self.adventure_id}:choice:{self.revision}" if self.pending_choice is not None else None

    def __post_init__(self) -> None:
        if not self.member_ids:
            self.member_ids = [self.character_id]
        validate_adventure_run_payload(self)

    @property
    def is_resolved(self) -> bool:
        return self.state == "resolved"

    @property
    def is_party(self) -> bool:
        return len(self.member_ids) > 1

    def _policy_engine(self) -> AdventurePolicyEngine:
        return AdventurePolicyEngine(self)

    def _party_members(self, world: "World") -> List["Character"]:
        return self._policy_engine().party_members(world)

    @staticmethod
    def _combat_score(members: List["Character"]) -> float:
        return AdventurePolicyEngine.combat_score(members)

    @staticmethod
    def _evasion_score(members: List["Character"]) -> float:
        return AdventurePolicyEngine.evasion_score(members)

    @staticmethod
    def _lore_score(members: List["Character"]) -> float:
        return AdventurePolicyEngine.lore_score(members)

    def _compute_injury_chance(self, members: List["Character"]) -> float:
        return self._policy_engine().compute_injury_chance(members)

    def _compute_loot_chance(self, members: List["Character"]) -> float:
        return self._policy_engine().compute_loot_chance(members)

    def _should_auto_retreat(self, members: List["Character"]) -> bool:
        return self._policy_engine().should_auto_retreat(members)

    def _tick_supply(self, rng: Any) -> None:
        self._policy_engine().tick_supply(rng)

    def _default_option_for_context(self, context: str) -> str:
        return self._policy_engine().default_option_for_context(context)

    def _clear_member_adventures(self, world: "World") -> None:
        if self.itinerary is not None and self.is_resolved:
            self.itinerary.active_leg = None
            self.itinerary.remaining_legs = []
            self.itinerary.waiting_for_route = False
            self.itinerary.waiting_since_tick = None
            self.itinerary.departure_tick = self.itinerary.arrival_tick = None
        for member_id in self.member_ids:
            member = world.get_character_by_id(member_id)
            if member is not None:
                member.active_adventure_id = None

    def to_dict(self) -> Dict[str, Any]:
        return AdventureSerialization.to_dict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AdventureRun":
        return AdventureSerialization.from_dict(cls, AdventureChoice, data)

    def step(self, character: "Character", world: "World", rng: Any = random) -> List[str]:
        return list(self.step_result(character, world, rng=rng).summaries)

    def step_result(self, character: "Character", world: "World", rng: Any = random) -> AdventureStepResult:
        return AdventureStateMachine(self, AdventureChoice).step(character, world, rng=rng)

    def resolve_choice(
        self,
        world: "World",
        character: "Character",
        option: Optional[str] = None,
    ) -> List[str]:
        return list(self.resolve_choice_result(world, character, option=option).summaries)

    def resolve_choice_result(
        self, world: "World", character: "Character", option: Optional[str] = None,
    ) -> AdventureStepResult:
        return AdventureChoiceResolver(self).resolve(world, character, option=option)

    def _record(self, summary: str, detail: str) -> None:
        self.summary_log.append(summary)
        self.detail_log.append(detail)

    def set_party_configuration(self, *, member_ids: List[str], policy: str, retreat_rule: str) -> None:
        self.member_ids = list(member_ids)
        self.policy = policy
        self.retreat_rule = retreat_rule
        validate_adventure_run_payload(self)


def create_adventure_run(
    character: "Character",
    world: "World",
    rng: Any = random,
    id_rng: Any = random,
) -> AdventureRun:
    """Create a new base adventure run for the leader character."""
    require_departure(character, world, leader=True)
    neighbors = world.get_neighboring_locations(character.location_id)
    risky = [loc for loc in neighbors if loc.region_type in ("forest", "mountain", "dungeon")]
    reachable = list(neighbors)
    if not risky:
        reachable_candidates = [
            world.get_location_by_id(location_id)
            for location_id in world.reachable_location_ids(character.location_id)
        ]
        reachable = [loc for loc in reachable_candidates if loc is not None]
        risky = [
            loc for loc in reachable
            if loc.region_type in ("forest", "mountain", "dungeon")
        ]
    candidates = risky or reachable
    if not candidates and not world.grid:
        raise ValueError("Cannot create adventure: world has no locations")
    if not candidates:
        if world.routes or world._route_graph_explicit:
            raise ValueError("Cannot create adventure: no reachable destinations")
        destination = world.random_location(rng=rng)
    else:
        destination = rng.choice(candidates)

    return exploration_run(character, world, destination, adventure_id=generate_adventure_id(id_rng))


def exploration_run(
    character: "Character", world: "World", destination: Any, *, adventure_id: str,
    sought_asset: str | None = None,
) -> AdventureRun:
    """Build the same journey and world pressure for random and chosen destinations."""
    origin_name = world.location_name(character.location_id)
    destination_name = world.location_name(destination.id)
    pressure = adventure_world_pressure(world, character.location_id, destination.id)
    danger_level = min(100, getattr(destination, "danger", 50) + pressure.danger_bonus)

    run = AdventureRun(
        character_id=character.char_id,
        character_name=character.name,
        origin=character.location_id,
        destination=destination.id,
        year_started=world.year,
        adventure_id=adventure_id,
        member_ids=[character.char_id],
        danger_level=danger_level,
    )
    run._record(
        tr("summary_adventure_set_out", name=character.name, origin=origin_name, destination=destination_name),
        tr("detail_adventure_set_out", name=character.name, origin=origin_name, destination=destination_name),
    )
    if sought_asset is not None:
        run.objective = AdventureObjective(sought_asset=sought_asset)
        run.objective.validate()
        run.policy = POLICY_RELIC if sought_asset == "lore_fragment" else POLICY_TREASURE
    run.detail_log.extend(pressure.detail_lines)
    return run
