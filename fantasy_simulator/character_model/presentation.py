"""Character display helpers and stat rolling."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional

from .personality import render_personality_feats, render_personality_summary
from ..i18n import tr, tr_term


if TYPE_CHECKING:
    from ..character import Character


def relation_target_label(tag: str, owner_id: str, target: Character | None) -> str:
    """Label the named person, including paired mentorship roles stored on their owners."""
    if tag in {"mentor", "disciple"}:
        # The standalone Grey Pass also has one-sided, target-facing mentor tags.
        # Only the paired convention establishes which person teaches the other.
        opposite = "disciple" if tag == "mentor" else "mentor"
        if target is None or not target.has_relation_tag(owner_id, opposite):
            return tr("event_type_relationship_mentorship")
        tag = opposite
    key = f"relation_tag_{tag}"
    label = tr(key)
    return label if label != key else tag


def _relation_lines(
    character: Character, names: Dict[str, str], lookup: Callable[[str], Character | None] | None,
) -> list[str]:
    relation_tags = character.relation_tags
    # Restoring scores and tag-only ties may change dict order. Rank for display only.
    family = {"spouse", "parent", "child", "co_parent", "family"}

    def rank(target: str) -> tuple[bool, str, str]:
        return family.isdisjoint(relation_tags[target]), names.get(target, target).casefold(), target

    shown = sorted(relation_tags, key=rank)[:5]
    heading = tr("relations_label")
    if len(shown) < len(relation_tags):
        heading += " " + tr("relations_preview", shown=len(shown), total=len(relation_tags))
    lines = [f"  {heading}"]
    for target in shown:
        peer = lookup(target) if lookup else None
        tags = ", ".join(relation_target_label(tag, character.char_id, peer) for tag in relation_tags[target])
        lines.append(f"    {names.get(target, target[:8])}: {tags}")
    return lines


def character_stat_block(
    character: Any,
    *,
    char_name_lookup: Optional[Dict[str, str]] = None,
    location_resolver: Callable[[str], str] | None = None,
    character_lookup: Callable[[str], Character | None] | None = None,
) -> str:
    location_name = character.location_display_name
    if location_resolver is not None and character.location_id:
        location_name = location_resolver(character.location_id)
    lines = [
        f"  {tr('name_label'):<10}: {character.name}",
        f"  {tr('race_job_label'):<10}: {tr_term(character.race)} {tr_term(character.job)}",
        f"  {tr('age_gender_label'):<10}: {character.age}  |  {tr('gender_label')}: {tr_term(character.gender)}",
        f"  {tr('location_label'):<10}: {location_name}",
        f"  {tr('status_label'):<10}: {tr('status_alive') if character.alive else tr('status_dead')}",
        f"  {tr('stats_label')}",
        (
            f"  {tr('stat_str')} {character.strength:>3}  |  "
            f"{tr('stat_int')} {character.intelligence:>3}  |  "
            f"{tr('stat_dex')} {character.dexterity:>3}"
        ),
        (
            f"  {tr('stat_wis')} {character.wisdom:>3}  |  "
            f"{tr('stat_cha')} {character.charisma:>3}  |  "
            f"{tr('stat_con')} {character.constitution:>3}"
        ),
    ]
    if getattr(character, "personality", None):
        lines.append(f"  {tr('personality_label'):<10}: {render_personality_summary(character.personality)}")
    if getattr(character, "personality_feats", []):
        lines.append(f"  {tr('features_label'):<10}: {render_personality_feats(character.personality_feats)}")
    if getattr(character, "known_languages", {}):
        languages = ", ".join(
            f"{language_key} {proficiency}"
            for language_key, proficiency in sorted(character.known_languages.items())
        )
        lines.append(f"  {tr('known_languages_label'):<10}: {languages}")
    if character.skills:
        top_skills = sorted(character.skills.items(), key=lambda x: -x[1])[:5]
        skill_str = "  |  ".join(f"{tr_term(k)}(Lv{v})" for k, v in top_skills)
        lines.append(f"  {tr('top_skills_label')}")
        lines.append(f"  {skill_str}")
    if character.injury_status != "none":
        lines.append(f"  {tr('injury_label'):<10}: {tr(f'injury_status_{character.injury_status}')}")
        if getattr(character, "care_adventure_id", None):
            lines.append("  " + tr("rescue_aftercare", location=location_name))
    if character.relation_tags:
        lines.extend(_relation_lines(character, char_name_lookup or {}, character_lookup))
    return "\n".join(lines)


def random_stats(
    base: int = 30,
    spread: int = 40,
    race_bonuses: Optional[Dict[str, int]] = None,
    rng: Any = random,
) -> Dict[str, int]:
    bonuses = race_bonuses or {}
    result: Dict[str, int] = {}
    for stat in ("strength", "intelligence", "dexterity", "wisdom", "charisma", "constitution"):
        raw = rng.randint(base, base + spread) + bonuses.get(stat, 0)
        result[stat] = max(1, min(100, raw))
    return result
