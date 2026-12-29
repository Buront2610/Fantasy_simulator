"""The words heard during a successful hand-off, before any borrowing."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..language.innovation_rules import MEDICINE_CONTACT

if TYPE_CHECKING:
    from ..content.setting_bundle_schema import WorldDefinition
    from ..world import World
    from ..world_event.models import WorldEventRecord


def _languages(definition: WorldDefinition, origin: str, destination: str) -> tuple[str, str] | None:
    source = definition.site_seed_by_id(origin)
    target = definition.site_seed_by_id(destination)
    if not source or not target or not source.language_key or not target.language_key:
        return None
    if source.language_key != target.language_key:
        return source.language_key, target.language_key
    return None


def bedside_speech(world: World, origin: str, destination: str, carrier: str, patient: str) -> dict[str, Any]:
    """Freeze only the two relevant proficiencies. Never re-query long dead speakers."""
    definition = world._setting_bundle.world_definition
    if not any(rule.trigger == MEDICINE_CONTACT for rule in definition.language_innovations):
        return {}
    languages = _languages(definition, origin, destination)
    speaker = world.get_character_by_id(carrier)
    listener = world.get_character_by_id(patient)
    if languages is None or speaker is None or listener is None:
        return {}
    donor, recipient = languages
    spoken = speaker.known_languages.get(donor, 0)
    heard = listener.known_languages.get(recipient, 0)
    if min(spoken, heard) < 35:
        return {}
    return {"medicine_speech": dict(origin=origin, donor=donor, recipient=recipient, spoken=spoken, heard=heard)}


def attested_exchange(definition: WorldDefinition, event: WorldEventRecord) -> tuple[str, str] | None:
    """Recover both language communities from the dated testimony, including after migration."""
    params = event.render_params
    if "medicine_speech" not in params:
        return None
    data = params["medicine_speech"]
    if (event.kind != MEDICINE_CONTACT or not isinstance(data, dict)
            or set(data) != {"origin", "donor", "recipient", "spoken", "heard"}
            or not isinstance(data["origin"], str) or not event.location_id
            or _languages(definition, data["origin"], event.location_id) != (data["donor"], data["recipient"])
            or any(type(data[k]) is not int or not 35 <= data[k] <= 100 for k in ("spoken", "heard"))):
        raise ValueError("Invalid medicine speech or language community")
    return data["donor"], data["recipient"]
