"""Bundle-authored biological time and social eligibility. No simulation RNG or process state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Mapping

from .lifespan import legacy_lifespan_years

if TYPE_CHECKING:
    from ..character import Character
    from ..content.setting_bundle import RaceDefinition, WorldDefinition
    from ..world import World


LEGACY_MATURITY_YEARS = 18
STAGES = ("child", "apprentice", "young", "prime", "middle", "old")
APPRENTICE_EVENTS = frozenset({"meeting", "skill_training"})
EVENTS = APPRENTICE_EVENTS | {
    "discovery", "journey", "battle", "marriage", "birth", "relationship_turning_point",
    "adventure", "adventure_leader", "rescue", "transport", "study",
}
RATIO_FIELDS = ("maturity_ratio", "prime_ratio", "middle_ratio", "old_ratio")


@dataclass(frozen=True)
class LifeStages:
    """Immutable compiled thresholds, shared safely by actors of one race."""

    lifespan: int
    reference: int | None
    maturity: float
    prime: float
    middle: float
    old: float
    minimum_stages: Mapping[str, str]
    enabled: bool

    @property
    def rate(self) -> float:
        """Reference years per calendar year, or 1 for a world without time scaling."""
        return self.reference / self.lifespan if self.reference else 1.0

    def age_range(self, lower: int, upper: int) -> tuple[int, int]:
        if not self.reference:
            return lower, upper
        lo = max(1, (lower * self.lifespan + self.reference - 1) // self.reference)
        return lo, max(lo, upper * self.lifespan // self.reference)

    def mature(self, age: int) -> bool:
        # Compare ratios, not rounded years: e.g. exactly 29 / 100 >= 0.29.
        return age / self.lifespan >= self.maturity

    def band(self, age: int) -> str:
        ratio = age / self.lifespan
        if ratio < self.prime:
            return "young"
        if ratio < self.middle:
            return "prime"
        return "middle" if ratio < self.old else "old"

    def stage(self, age: int) -> str:
        """The social clock may trail the biological clock; adulthood is a hard floor."""
        if not self.enabled or self.mature(age):
            return self.band(age)
        return "child" if age / self.lifespan < self.maturity / 2 else "apprentice"

    def allows(self, age: int, event: str) -> bool:
        if not self.enabled:
            return True
        if not self.minimum_stages:
            return self.mature(age)
        required = self.minimum_stages.get(event, "young")
        return STAGES.index(self.stage(age)) >= STAGES.index(required)


def for_race(definition: WorldDefinition, race_name: str) -> LifeStages:
    """Compile one race; older bundles and names unknown to a replacement bundle still work."""
    race = next((item for item in definition.races if item.name == race_name), None)
    return _compile(definition, race_name, race)


def _compile(definition: WorldDefinition, race_name: str, race: RaceDefinition | None) -> LifeStages:
    lifespan = (race.lifespan_years if race else None) or legacy_lifespan_years(race_name)
    reference = definition.lifecycle_reference_lifespan_years
    minimum_stages = definition.lifecycle_minimum_stages
    # A partially authored roster must not let a newborn bypass the gate by inheriting
    # its other parent's race. Unspecified races keep the legacy age of maturity.
    enabled = bool(reference or minimum_stages) or any(
        getattr(item, field) is not None for item in definition.races for field in RATIO_FIELDS
    )
    return LifeStages(
        lifespan=lifespan,
        reference=reference,
        maturity=(race.maturity_ratio if race and race.maturity_ratio is not None
                  else LEGACY_MATURITY_YEARS / (reference or lifespan)),
        prime=race.prime_ratio if race and race.prime_ratio is not None else 0.35,
        middle=race.middle_ratio if race and race.middle_ratio is not None else 0.60,
        old=race.old_ratio if race and race.old_ratio is not None else 0.85,
        minimum_stages=dict(minimum_stages),
        enabled=enabled,
    )


def compile_life_stages(definition: WorldDefinition) -> dict[str, LifeStages]:
    """Build a non-persistent index when the world installs its defensive bundle copy."""
    return {race.name: _compile(definition, race.name, race) for race in definition.races}


def life_stages(char: Character, world: World) -> LifeStages:
    profile = world._life_stages.get(char.race)
    if profile is not None:
        return profile
    return for_race(world._setting_bundle.world_definition, char.race)


def can_participate(char: Character, world: World, event: str) -> bool:
    """Only the age gate. Health, physical presence and availability remain caller concerns."""
    return life_stages(char, world).allows(char.age, event)


def available_for_event(actor: Character) -> bool:
    """Ambient events cannot move, commit or fight actors already on a mission."""
    return actor.alive and actor.active_adventure_id is None and actor.injury_status != "dying"


def require_participants(world: World, event: str, *actors: Character) -> None:
    """Reject an ineligible direct command before it can mutate state or consume randomness."""
    if len(actors) > 1 and len({actor.char_id for actor in actors}) != len(actors):
        raise ValueError(f"Expected distinct participants for {event}")
    for actor in actors:
        if not available_for_event(actor):
            raise ValueError(f"Character {actor.char_id} unavailable for {event}")
        if not can_participate(actor, world, event):
            raise ValueError(f"Life stage does not allow {event} for {actor.char_id}")


def can_depart(char: Character, world: World, *, leader: bool = False, purpose: str = "explore") -> bool:
    """Every expedition requires the base gate plus any leadership or special-duty threshold."""
    if char.care_adventure_id is not None:
        return False
    stages = life_stages(char, world)
    return (stages.allows(char.age, "adventure")
            and (not leader or stages.allows(char.age, "adventure_leader"))
            and (purpose == "explore" or stages.allows(char.age, purpose)))


def require_departure(char: Character, world: World, *, leader: bool = False, purpose: str = "explore") -> None:
    if char.care_adventure_id is not None:
        raise ValueError(f"Character {char.char_id} is still receiving rescue aftercare")
    if not can_depart(char, world, leader=leader, purpose=purpose):
        raise ValueError(f"Life stage does not allow departure for {char.char_id} ({purpose})")


def validate_life_stages(definition: WorldDefinition, *, source: str) -> None:
    """Fail before installing an invalid settings profile, including mutable authored bundles."""
    reference = definition.lifecycle_reference_lifespan_years
    if reference is not None and (type(reference) is not int or reference <= LEGACY_MATURITY_YEARS):
        raise ValueError(f"{source}: lifecycle_reference_lifespan_years must be an integer greater than 18")
    rules = definition.lifecycle_minimum_stages
    if not isinstance(rules, dict):
        raise ValueError(f"{source}: lifecycle_minimum_stages must be an object")
    for event, stage in rules.items():
        if event not in EVENTS or stage not in STAGES[1:]:
            raise ValueError(f"{source}: invalid lifecycle_minimum_stages entry {event!r}: {stage!r}")
        if stage == "apprentice" and event not in APPRENTICE_EVENTS:
            raise ValueError(f"{source}: {event} requires at least young adulthood")
    for race in definition.races:
        _validate_race(definition, race, source=source)


def _validate_race(definition: WorldDefinition, race: RaceDefinition, *, source: str) -> None:
    for field in RATIO_FIELDS:
        ratio: Any = getattr(race, field)
        if ratio is not None and (type(ratio) not in (int, float) or not 0 < ratio < 1):
            raise ValueError(f"{source}: {field} must be a fraction in (0, 1) for {race.name}")
    profile = _compile(definition, race.name, race)
    if not profile.prime < profile.middle < profile.old:
        raise ValueError(f"{source}: expected prime_ratio < middle_ratio < old_ratio for {race.name}")
