"""Serialization helpers for ``Character``."""

from __future__ import annotations

from typing import Any, Callable, Dict

from .domain import (
    CharacterNarrativeState,
    clamp_relationship_score,
    clamp_skill_level,
    expand_relationship_details,
)


def _validate_identity(data: Dict[str, Any]) -> None:
    if type(data["age"]) is not int:
        raise ValueError("Character age must be an integer")
    for name in ("name", "gender", "race", "job"):
        if not isinstance(data[name], str):
            raise ValueError(f"Character {name} must be a string")
    if not isinstance(data.get("alive", True), bool):
        raise ValueError("Character alive must be a boolean")
    if "char_id" in data and (not isinstance(data["char_id"], str) or not data["char_id"]):
        raise ValueError("char_id must be a non-empty string")
    state = data.get("narrative_state", {})
    if not isinstance(state, dict):
        raise ValueError("Character narrative_state must be an object")
    spouse = state.get("spouse_id", data.get("spouse_id"))
    if spouse is not None and spouse == data.get("char_id"):
        raise ValueError("spouse_id must not refer to the same character")


def serialize_character(character: Any) -> Dict[str, Any]:
    abilities_payload = character.abilities.to_dict()
    narrative_payload = character.narrative_state.to_dict()
    relationship_payload = {
        target_id: detail.to_dict()
        for target_id, detail in character.relationship_details.items()
    }
    data = {
        "char_id": character.char_id,
        "name": character.name,
        "age": character.age,
        "gender": character.gender,
        "race": character.race,
        **({"culture_key": character.culture_key} if character.culture_key is not None else {}),
        "job": character.job,
        **abilities_payload,
        "abilities": abilities_payload,
        "skills": dict(character.skills),
        "personality": dict(character.personality),
        "personality_feats": list(character.personality_feats),
        "known_languages": dict(getattr(character, "known_languages", {})),
        "relationships": dict(character.relationships),
        "relationship_details": relationship_payload,
        "alive": character.alive,
        "location_id": character.location_id,
        "residence_location_id": character.residence_location_id,
        **({"care_adventure_id": character.care_adventure_id} if character.care_adventure_id is not None else {}),
        **narrative_payload,
        "narrative_state": narrative_payload,
        "relation_tags": {k: list(v) for k, v in character.relation_tags.items()},
        "relation_tag_sources": {k: list(v) for k, v in character.relation_tag_sources.items()},
    }
    _validate_identity(data)
    return data


def _restore_relationships(
    data: Dict[str, Any],
) -> tuple[dict[str, int], dict[str, list[str]], dict[str, list[str]]]:
    """Restore scores, tags and evidence together from rich or legacy views."""
    relationships = {
        k: clamp_relationship_score(v)
        for k, v in data.get("relationships", {}).items()
    }
    relation_tags = {
        k: list(v) for k, v in data.get("relation_tags", {}).items()
    }
    relation_tag_sources = {
        k: list(v) for k, v in data.get("relation_tag_sources", {}).items()
    }
    if data.get("relationship_details"):
        original_scores = relationships
        relationships, relation_tags, relation_tag_sources = expand_relationship_details(
            data["relationship_details"]
        )
        # The rich view uses zero for a missing score. In dual-format saves,
        # distinguish tag-only ties from an explicitly recorded neutral score.
        # Rich-only saves keep their zero scores, as do all non-zero values.
        if "relationships" in data:
            relationships = {
                target: score for target, score in relationships.items()
                if score or target in original_scores or target not in relation_tags
            }
    return relationships, relation_tags, relation_tag_sources


def deserialize_character(
    character_cls: Any,
    data: Dict[str, Any],
    *,
    location_resolver: Callable[[str], str] | None = None,
    legacy_location_resolver: Callable[[str], str] | None = None,
) -> Any:
    _validate_identity(data)
    ability_payload = data.get("abilities", {})
    # Nested state takes precedence over flat legacy fields, including explicit nulls.
    narrative = CharacterNarrativeState.from_dict({**data, **data.get("narrative_state", {})})
    skills = {
        k: clamp_skill_level(v)
        for k, v in data.get("skills", {}).items()
    }
    relationships, relation_tags, relation_tag_sources = _restore_relationships(data)

    location_id = data.get("location_id")
    if location_id is None:
        old_name = data.get("location", "Aethoria Capital")
        if location_resolver is not None:
            location_id = location_resolver(old_name)
        elif legacy_location_resolver is not None:
            location_id = legacy_location_resolver(old_name)
        else:
            location_id = old_name

    return character_cls(
        name=data["name"],
        age=data["age"],
        gender=data["gender"],
        race=data["race"],
        job=data["job"],
        strength=ability_payload.get("strength", data.get("strength", 10)),
        intelligence=ability_payload.get("intelligence", data.get("intelligence", 10)),
        dexterity=ability_payload.get("dexterity", data.get("dexterity", 10)),
        wisdom=ability_payload.get("wisdom", data.get("wisdom", 10)),
        charisma=ability_payload.get("charisma", data.get("charisma", 10)),
        constitution=ability_payload.get("constitution", data.get("constitution", 10)),
        skills=skills,
        personality=data.get("personality"),
        personality_feats=data.get("personality_feats"),
        known_languages=data.get("known_languages"),
        relationships=relationships,
        alive=data.get("alive", True),
        location_id=location_id,
        residence_location_id=data.get("residence_location_id"),
        care_adventure_id=data.get("care_adventure_id"),
        culture_key=data.get("culture_key"),
        char_id=data.get("char_id"),
        **narrative.to_dict(),
        relation_tags=relation_tags,
        relation_tag_sources=relation_tag_sources,
    )
