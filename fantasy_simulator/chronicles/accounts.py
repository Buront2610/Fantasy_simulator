"""Who had grounds to write? Only use public, structured facts and actual participants."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterator

from ..character_model.culture import local_culture
from ..content.aethoria_customs import TRADITIONAL_SEATS
from ..world_event.injury import DEATH_KINDS, death_subject, rescue_pair
from ..world_language.teaching import Lesson
from ..world_location.names import inscribed_name

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class Account:
    site_id: str
    voice: str
    names: dict[str, str]


def _value(event: WorldEventRecord, key: str) -> str:
    value = event.render_params.get(key)
    return value if isinstance(value, str) and value.strip() else ""


def _seat(world: World, faction: str) -> str:
    definition = world._setting_bundle.world_definition
    if not faction or not any(entry.key == faction for entry in definition.faction_entries()):
        return ""
    seat = next((s.location_id for s in definition.site_seeds if s.controlling_faction_id == faction), "")
    if not seat and definition.world_key == "aethoria":
        seat = TRADITIONAL_SEATS.get(faction, "")
    return seat


_WARS = {
    "war_declared": ("aggressor_faction_id", "target_faction_id", "challenge", "summons"),
    "war_battle": ("winner_faction_id", "loser_faction_id", "victory", "loss"),
    "war_ended": ("aggressor_faction_id", "target_faction_id", "peace", "peace"),
}


def _war(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    a, b, first, second = _WARS[event.kind]
    left, right = _seat(world, _value(event, a)), _seat(world, _value(event, b))
    if not left or not right or left == right:
        return
    x, y, place = inscribed_name(world, left), inscribed_name(world, right), inscribed_name(world, site)
    yield Account(left, first, dict(first=x, second=y, place=place))
    yield Account(right, second, dict(first=y, second=x, place=place))
    # The town witnessed the clash. It need not endorse either claim to victory.
    if event.kind == "war_battle":
        x, y = sorted((x, y))
        first = "clash"
    yield Account(site, first, dict(first=x, second=y, place=place))


def _government(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    place = inscribed_name(world, site)
    for key, verb in (("new_faction_id", "acquire"), ("old_faction_id", "cede")):
        seat = _seat(world, _value(event, key))
        if seat and (name := inscribed_name(world, seat)):
            yield Account(seat, verb, dict(ruler=name, place=place))
            yield Account(site, verb, dict(ruler=name, place=place))


def _rename(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    old, new = _value(event, "old_name"), _value(event, "new_name")
    if old != new:
        yield Account(site, "rename", dict(old=old, new=new))


def _journey(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    if batch := event.render_params.get("consignment"):
        names = dict(person=_value(event, "name"), place=inscribed_name(world, site))
        yield Account(_value(event, "from_location_id"), "carry_" + batch["goods"], names)
        yield Account(site, "give_" + batch["goods"], names)


def _road(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    left, right = _value(event, "from_location_id"), _value(event, "to_location_id")
    verb = "closed" if event.kind == "route_blocked" else "open"
    extra: dict[str, str] = {}
    if event.kind == "adventure_road_repaired":
        repair = event.render_params.get("repair")
        if not isinstance(repair, dict) or not event.primary_actor_id or repair.get("destination") != site:
            return
        if not isinstance(repair.get("other_end"), str):
            return
        left, right, verb = site, repair["other_end"], "repair"
        extra["person"] = _value(event, "name")
    if not isinstance(right, str) or left == right or site not in (left, right):
        return
    for here, there in ((left, right), (right, left)):
        yield Account(here, verb, dict(here=inscribed_name(world, here), there=inscribed_name(world, there), **extra))


def _kin_seat(world: World, actor_id: str, site: str) -> str:
    """A household also records its member's story at the first seat of its own culture."""
    actor = world.get_character_by_id(actor_id)
    if not actor or not actor.culture_key:
        return ""
    definition = world._setting_bundle.world_definition
    if actor.culture_key == local_culture(definition, site):
        return site
    return next((rule.home_site_ids[0] for rule in definition.culture_rules
                 if rule.culture_key == actor.culture_key and rule.home_site_ids), "")


def _lesson(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    lesson = Lesson(**event.render_params["lesson"])
    yield Account(site, lesson.voice, lesson.bindings(_value(event, "name")))


def _recital(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    word = event.render_params["recital"]["form"]
    yield Account(site, "recital", dict(person=_value(event, "name"), form=f"‹{word}›"))


def _arrival(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    if event.primary_actor_id and not event.secondary_actor_ids and "arrival_speech" in event.render_params:
        yield Account(site, "arrival", dict(person=_value(event, "name"), place=inscribed_name(world, site)))


def _life(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    if event.kind == "birth":
        subject, label, verb = event.primary_actor_id, "child", "birth"
        if event.render_params.get("child_id", subject) != subject:
            return
    else:
        subject = death_subject(event)
        label, verb = ("loser" if event.kind == "battle_fatal" else "name"), "death"
    if not subject:
        return
    names = dict(person=_value(event, label), place=inscribed_name(world, site))
    yield Account(site, verb, names)
    yield Account(_kin_seat(world, subject, site), verb, names)


def rescuers_and_patients(event: WorldEventRecord) -> tuple[str, str] | None:
    """Hospital and travel reports put the patient in different positions."""
    if event.kind == "adventure_rescued":
        return rescue_pair(event)
    if event.kind == "dying_rescued" and len(event.secondary_actor_ids) == 1:
        a, b = event.secondary_actor_ids[0], event.primary_actor_id
        if a and b and a != b:
            return a, b
    return None


def participants(event: WorldEventRecord) -> tuple[str, str] | None:
    """Return the two people in the account, in the order of the on-site version."""
    if event.kind in ("marriage", "adventure_medicine_given", "adventure_medicine_missed"):
        if event.kind == "adventure_medicine_missed" and event.render_params.get("reason") != "late":
            return None
        a = event.primary_actor_id
        b = event.secondary_actor_ids[0] if len(event.secondary_actor_ids) == 1 else None
        return (a, b) if a and b and a != b else None
    return rescuers_and_patients(event)


def _pair(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    pair = participants(event)
    if not pair:
        return
    a, b = pair
    if event.kind in ("adventure_medicine_given", "adventure_medicine_missed"):
        x, y = _value(event, "name"), _value(event, "patient")
        normal, reverse = ("treat", "treated") if event.kind == "adventure_medicine_given" else ("late", "waited")
    elif event.kind == "marriage":
        normal = reverse = "wedding"
        x, y = _value(event, "name1"), _value(event, "name2")
    else:
        normal, reverse = "rescue", "survival"
        if event.kind == "adventure_rescued":
            x, y = _value(event, "name"), _value(event, "target")
        else:
            x, y = _value(event, "rescuer"), _value(event, "name")
    place = inscribed_name(world, site)
    yield Account(_kin_seat(world, a, site), normal, dict(first=x, second=y, place=place))
    yield Account(_kin_seat(world, b, site), reverse, dict(first=y, second=x, place=place))
    yield Account(site, normal, dict(first=x, second=y, place=place))


PUBLICATION_KINDS = {"tablet_studied", "discovery"}


def is_publication(event: WorldEventRecord) -> bool:
    note = event.render_params.get("chronicle")
    return (event.kind in PUBLICATION_KINDS and isinstance(note, dict)
            and note.get("action") == "study" and note.get("published") is True)


def _reading(world: World, event: WorldEventRecord, site: str) -> Iterator[Account]:
    """An interpreter's own community remembers their reading, not a copy of the source event."""
    if event.primary_actor_id and is_publication(event):
        home = _kin_seat(world, event.primary_actor_id, site)
        findspot = event.render_params["chronicle"]["site_id"]
        yield Account(home, "reading", dict(person=_value(event, "name"), findspot=inscribed_name(world, findspot)))


WRITERS = {
    **dict.fromkeys(PUBLICATION_KINDS, _reading),
    **dict.fromkeys(_WARS, _war),
    **dict.fromkeys((*DEATH_KINDS, "birth"), _life),
    **dict.fromkeys(("marriage", "adventure_rescued", "dying_rescued"), _pair),
    **dict.fromkeys(("route_blocked", "route_reopened", "adventure_road_repaired"), _road),
    "migrant_speech": _arrival,
    "journey": _journey,
    "word_taught": _lesson,
    "tablet_recited": _recital,
    "adventure_medicine_given": _pair,
    "adventure_medicine_missed": _pair,
    "location_renamed": _rename,
    "location_faction_changed": _government,
}
