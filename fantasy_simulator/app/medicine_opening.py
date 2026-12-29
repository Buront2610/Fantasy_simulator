"""The monastery's last pledged dose, played under ordinary campaign rules."""

from __future__ import annotations

from ..assets.ledger import AssetLedger
from ..assets.medicine import INGREDIENT
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER
from ..character import Character
from ..i18n import tr
from ..simulation.engine import Simulator
from ..world_language.inscriptions import inscribe_new_caches
from .campaign import campaign_world
from .medicine import request_medicine

MONASTERY = "loc_skyveil_monastery"
TOWN = "loc_silverbrook"
DUE_DAYS = 20


def new_medicine(*, seed: int = 10) -> Simulator:
    world = campaign_world()
    stores = AssetLedger()
    stores.seed_site(MONASTERY)
    inscribe_new_caches(world, stores)
    world.assets = stores
    for key, home, score, skill in (
        ("selka", MONASTERY, 45, "First Aid"), ("luin", MONASTERY, 76, "Navigation"),
        ("rowan", TOWN, 54, "Track"),
    ):
        actor = Character(
            tr(f"medicine.{key}"), 26, "Female" if key != "rowan" else "Male", "Human", "Warrior",
            char_id=key, location_id=home, residence_location_id=home,
            strength=55, constitution=58, intelligence=47, dexterity=score, wisdom=score, charisma=46,
            skills={"Swordsmanship": 2, skill: 8 if key == "luin" else 3},
            injury_status="serious" if key == "rowan" else "none",
        )
        world.add_character(actor)
    site = AssetRef("site", MONASTERY)
    for donor, resource, amount in (("selka", INGREDIENT, 1), ("luin", "moon_silver", ROAD_SILVER)):
        stores.transfer_stock(resource, site, site, AssetRef("character", donor), site, amount,
                              operation_id=f"medicine:stock:{donor}", tick=0)
    sim = Simulator(world, events_per_year=0, seed=seed)
    route = next(r for r in world.get_routes_for_site(MONASTERY) if r.other_end(MONASTERY) == TOWN)
    world.apply_route_blocked_change(route.route_id, True, recording=sim._world_change_recording())
    request_medicine(sim, "rowan", DUE_DAYS)
    return sim
