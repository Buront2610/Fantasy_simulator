"""A merchant's first outbound consignment from each settlement each year.

These are the public market's goods. No stock is taken from an adventurer's
pack. The two accounts are the durable record of the year's allotment.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..content.setting_bundle_schema import WorldDefinition
    from ..content.setting_bundle_schema_core import SiteSeedDefinition
    from ..world import World
    from ..world_event.models import WorldEventRecord


def _export(site: SiteSeedDefinition) -> str:
    if "forge" in site.tags:
        return "iron"
    if "mill" in site.tags:
        return "bread"
    if site.region_type in {"city", "town", "village", "port"} or "market" in site.tags:
        return "salt"
    return ""


def _goods(definition: WorldDefinition, origin: str, destination: str) -> str:
    sites = definition.site_seed_index()
    target = sites.get(destination)
    if not target or origin == destination or origin not in sites:
        return ""
    if target.region_type not in {"city", "town", "village", "port"} and "market" not in target.tags:
        return ""
    return _export(sites[origin])


def journey_leg(world: World, event: WorldEventRecord) -> tuple[str, str, str] | None:
    """Only an actual, completed public journey over an open edge can move a parcel."""
    params = event.render_params
    origin = params.get("from_location_id")
    target = params.get("to_location_id")
    if (event.kind != "journey" or event.visibility != "public" or event.year != world.year
            or event.summary_key != "events.journey.summary" or not event.primary_actor_id
            or not isinstance(origin, str) or not target or target != event.location_id or origin == target
            or not world._setting_bundle.world_definition.regional_annals):
        return None
    actor = world.get_character_by_id(event.primary_actor_id)
    if not actor or not actor.alive or actor.location_id != target or params.get("name") != actor.name:
        return None
    for route in world.get_routes_for_site(origin):
        if not route.blocked and route.other_end(origin) == target:
            return origin, target, route.route_id
    return None


def allotment(event: WorldEventRecord) -> tuple[str, int]:
    return event.render_params["from_location_id"], event.year


def dispatch(world: World, event: WorldEventRecord, leg: tuple[str, str, str]) -> WorldEventRecord:
    origin, target, route = leg
    actor = world.get_character_by_id(event.primary_actor_id or "")
    if not actor or actor.job != "Merchant":
        return event
    goods = _goods(world._setting_bundle.world_definition, origin, target)
    if not goods or any("consignment" in past.render_params and allotment(past) == (origin, event.year)
                        for past in reversed(world.event_records)):
        return event
    batch = dict(goods=goods, loads=2, route=route)
    return replace(event, render_params={**event.render_params, "consignment": batch})


def joins(world: World, route_id: object, origin: str, target: str) -> bool:
    """A road can be closed after the journey."""
    return any(r.route_id == route_id and r.other_end(origin) == target for r in world.get_routes_for_site(origin))


def check_carrier(world: World, event: WorldEventRecord, route: object, *, characters: bool) -> tuple[str, str]:
    params = event.render_params
    origin = params.get("from_location_id")
    target = event.location_id
    if (event.kind != "journey" or event.summary_key != "events.journey.summary" or event.visibility != "public"
            or not event.primary_actor_id or (characters and not world.get_character_by_id(event.primary_actor_id))
            or not isinstance(origin, str) or not target or origin == target or target != params.get("to_location_id")
            or not isinstance(params.get("name"), str) or not params["name"].strip()
            or event.year > world.year or not joins(world, route, origin, target)):
        raise ValueError("Invalid carrier journey")
    return origin, target


def check_delivery(
    world: World, definition: WorldDefinition, event: WorldEventRecord, spent: set[tuple[str, int]],
) -> None:
    if "consignment" not in event.render_params and not (event.kind == "journey" and event.tablets):
        return
    origin, target = event.render_params.get("from_location_id"), event.location_id
    batch = event.render_params.get("consignment")
    if (not definition.regional_annals or event.kind != "journey" or not event.primary_actor_id
            or event.summary_key != "events.journey.summary" or not isinstance(origin, str)
            or not target or target != event.render_params.get("to_location_id") or not isinstance(batch, dict)
            or type(batch.get("loads")) is not int or allotment(event) in spent):
        raise ValueError("Invalid market journey or duplicate allotment")
    goods = _goods(definition, origin, target)
    if (not goods or batch != dict(goods=goods, loads=2, route=batch.get("route"))
            or not joins(world, batch["route"], origin, target)
            or {t.site_id: t.frame_key for t in event.tablets} != {
                origin: "annals_carry_" + goods, target: "annals_give_" + goods,
            }):
        raise ValueError("Invalid consignment or missing market record")
    spent.add(allotment(event))
