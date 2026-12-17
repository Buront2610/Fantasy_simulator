"""Character assembly routines for random and template creation."""

from __future__ import annotations

import random
from typing import Any, Callable, Dict, Sequence

from ..character_model.life_stages import for_race
from ..character import Character, random_stats
from ..character_model.founder_background import attach_founder_background
from ..character_model.personality import generate_personality_feats_for_character, generate_personality_for_character
from .naming import GENDERS, random_name
from ..content.setting_bundle import NamingRulesDefinition, WorldDefinition
from ..i18n import tr, tr_term
from .templates import TEMPLATES


NamingRulesResolver = Callable[..., NamingRulesDefinition]


def add_origin_history(char: Character, *, founder_background: bool = True) -> None:
    """Attach the localized birth history line shared by creation paths."""
    char.add_history(tr("history_born_into_world", race=tr_term(char.race), job=tr_term(char.job)))
    if founder_background:
        attach_founder_background(char)


def create_random_character(
    *,
    race_entries: Sequence[tuple[str, str, Dict[str, int]]],
    job_entries: Sequence[tuple[str, str, list[str]]],
    naming_rules_for_identity: NamingRulesResolver,
    definition: WorldDefinition,
    extra_skill_pool: Sequence[str],
    name: str | None = None,
    rng: Any = random,
    tribe: str | None = None,
    region: str | None = None,
    founder_background: bool = True,
) -> Character:
    """Build a random character from resolved race/job catalogs."""
    gender = rng.choice(GENDERS)
    race_entry = rng.choice(list(race_entries))
    race = race_entry[0]
    race_bonuses = race_entry[2]

    job_entry = rng.choice(list(job_entries))
    job = job_entry[0]
    job_skills = job_entry[2]

    age = rng.randint(*for_race(definition, race).age_range(16, 55))
    char_name = name or random_name(
        gender,
        naming_rules_for_identity(race=race, tribe=tribe, region=region),
        rng=rng,
    )
    stats = random_stats(base=25, spread=45, race_bonuses=race_bonuses, rng=rng)

    skills: Dict[str, int] = {}
    for skill in job_skills:
        skills[skill] = rng.randint(1, 3)
    extra_skills = rng.sample(list(extra_skill_pool), k=min(2, len(extra_skill_pool)))
    for skill in extra_skills:
        if skill not in skills:
            skills[skill] = 1

    char_rng = rng if isinstance(rng, random.Random) else None
    char = Character(
        name=char_name,
        age=age,
        gender=gender,
        race=race,
        job=job,
        skills=skills,
        rng=char_rng,
        strength=stats["strength"],
        intelligence=stats["intelligence"],
        dexterity=stats["dexterity"],
        wisdom=stats["wisdom"],
        charisma=stats["charisma"],
        constitution=stats["constitution"],
    )
    char.personality = generate_personality_for_character(char)
    char.personality_feats = generate_personality_feats_for_character(char)
    add_origin_history(char, founder_background=founder_background)
    return char


def create_template_character(
    *,
    template_name: str,
    naming_rules_for_identity: NamingRulesResolver,
    definition: WorldDefinition,
    name: str | None = None,
    rng: Any = random,
    tribe: str | None = None,
    region: str | None = None,
    founder_background: bool = True,
) -> Character:
    """Build a character from a built-in Aethoria template."""
    key = template_name.lower().strip()
    if key not in TEMPLATES:
        available = ", ".join(TEMPLATES.keys())
        raise ValueError(f"Unknown template '{template_name}'. Available: {available}")

    template = TEMPLATES[key]
    race = template["race"]
    job = template["job"]
    gender = rng.choice(GENDERS)
    char_name = name or random_name(
        gender,
        naming_rules_for_identity(race=race, tribe=tribe, region=region),
        rng=rng,
    )
    age = rng.randint(*for_race(definition, race).age_range(20, 40))
    stats = {stat: max(1, min(100, value + rng.randint(-5, 5))) for stat, value in template["base_stats"].items()}
    skills = dict(template["skills"])

    char_rng = rng if isinstance(rng, random.Random) else None
    char = Character(
        name=char_name,
        age=age,
        gender=gender,
        race=race,
        job=job,
        skills=skills,
        rng=char_rng,
        strength=stats["strength"],
        intelligence=stats["intelligence"],
        dexterity=stats["dexterity"],
        wisdom=stats["wisdom"],
        charisma=stats["charisma"],
        constitution=stats["constitution"],
    )
    char.personality = generate_personality_for_character(char)
    char.personality_feats = generate_personality_feats_for_character(char)
    add_origin_history(char, founder_background=founder_background)
    return char


def create_newborn_character(
    *, race: str, job: str, region: str | None, definition: WorldDefinition,
    naming_rules_for_identity: NamingRulesResolver, rng: Any,
) -> Character:
    """Roll aptitude and name for the inherited identity, not for an unrelated adult."""
    gender = rng.choice(GENDERS)
    name = random_name(gender, naming_rules_for_identity(race=race, region=region), rng=rng)
    bonuses = next((item.stat_bonuses for item in definition.races if item.name == race), {})
    stats = random_stats(base=25, spread=45, race_bonuses=bonuses, rng=rng)
    child = Character(
        name=name, age=0, gender=gender, race=race, job=job, location_id=region or "",
        rng=rng if hasattr(rng, "getrandbits") else None,
        strength=stats["strength"], intelligence=stats["intelligence"], dexterity=stats["dexterity"],
        wisdom=stats["wisdom"], charisma=stats["charisma"], constitution=stats["constitution"],
    )
    child.personality = generate_personality_for_character(child)
    child.personality_feats = generate_personality_feats_for_character(child)
    return child
