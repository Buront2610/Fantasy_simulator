"""Two interrupted journeys in an ordinary Aethoria world. No special rules after setup."""

from __future__ import annotations

from ..adventure.roadwork import available_repairs
from ..assets.ledger import AssetLedger
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER
from ..character import Character
from ..i18n import tr
from ..world import World
from ..world_language.inscriptions import inscribe_new_caches
from .engine import Simulator
from .transport_plans import RepairForecast

# The two couriers still own their cargo after dropping it off. Only Mira has silver.
JOURNEYS = (
    ("tess", "loc_thornwood", "loc_frostpeak_summit"),
    ("ivo", "loc_ironvein_mine", "loc_stormwatch_keep"),
)
DEPOT = "loc_ashenvale"


def _courier(world: World, key: str, home: str, skill: str, language: str) -> None:
    actor = Character(
        tr(f"crossroads.{key}"), 27, "Male" if key == "ivo" else "Female", "Human", "Warrior",
        char_id=key, location_id=home, residence_location_id=home,
        strength=55, constitution=58, intelligence=47, dexterity=50, wisdom=52, charisma=46,
        skills={"Swordsmanship": 2, skill: 3}, known_languages={language: 62},
    )
    world.add_character(actor)
    resource, quantity = ("moon_silver", ROAD_SILVER) if key == "mira" else ("monster_trophy", 1)
    site = AssetRef("site", home)
    world.assets.transfer_stock(
        resource, site, site, AssetRef("character", key), site, quantity,
        operation_id=f"crossroads:stock:{key}", tick=0,
    )


def new_crossroads() -> Simulator:
    """Start on the first playable morning after the deliveries and the closures."""
    world = World()
    stores = AssetLedger()
    stores.seed_site(DEPOT)
    for _, home, target in JOURNEYS:
        stores.seed_site(home)
        stores.seed_site(target)
    inscribe_new_caches(world, stores)
    world.assets = stores

    for key, home, _ in JOURNEYS:
        skill, language = ("First Aid", "sindral") if key == "tess" else ("Navigation", "khazic")
        _courier(world, key, home, skill, language)
    _courier(world, "mira", DEPOT, "Track", "sindral")
    sim = Simulator(world, seed=3, world_changes_per_year=1)
    for key, _, target in JOURNEYS:
        sim.start_cargo_transport(key, target, "monster_trophy", 1, source_kind="site")

    sim.advance_days(16)
    for key, _, target in JOURNEYS:
        actor = world.get_character_by_id(key)
        if actor is None or actor.location_id != target:
            raise ValueError("Crossroads courier has not reached the archive")
        holder = AssetRef("character", key)
        world.assets.move_artifact(f"artifact:{target}:lore", holder, holder, operation_id=f"crossroads:letter:{key}",
                                   tick=sim.elapsed_days, reason="recovered")
        for route in world.get_routes_for_site(target):
            world.apply_route_blocked_change(route.route_id, True, recording=sim._world_change_recording())
    sim.advance_days(14)
    return sim


def opening_repairs(sim: Simulator) -> list[RepairForecast]:
    """Offer the two direct roads home. All other options remain in the normal freight menu."""
    world = sim.world
    carrier = world.get_character_by_id("mira")
    if carrier is None:
        return []
    return [
        sim.preview_road_repair(carrier, order)
        for _, home, target in JOURNEYS
        for order in available_repairs(world, [home]) if order.other_end == target
    ]
