"""Two interrupted journeys in an ordinary Aethoria world. No special rules after setup."""

from __future__ import annotations

from ..adventure import AdventureRun
from ..assets.ledger import AssetLedger
from ..assets.models import AssetRef
from ..assets.roadwork import ROAD_SILVER, RepairOrder
from ..character import Character
from ..i18n import tr
from ..world import World
from ..world_language.inscriptions import inscribe_new_caches
from ..simulation.engine import Simulator
from .campaign import campaign_world
from .inscription_studies import StudyOption, _copy_on_arrival, study_options
from .relief import rescue_calls, start_rescue
from .transport_plans import (
    RepairForecast, SurveyRepair, WorkHazards, cargo_destinations, cargo_options, repair_hazards, surveyed_orders,
    surveyed_repairs,
)

# The two couriers still own their cargo after dropping it off. Only Mira has silver.
JOURNEYS = (
    ("tess", "loc_thornwood", "loc_frostpeak_summit"),
    ("ivo", "loc_ironvein_mine", "loc_stormwatch_keep"),
)
DEPOT = "loc_ashenvale"
OPENING_DAYS = 46
LEGACY_YEARS = 65


def _courier(world: World, key: str, home: str, skill: str, language: str) -> None:
    actor = Character(
        tr(f"crossroads.{key}"), 27, "Male" if key == "ivo" else "Female", "Human", "Warrior",
        char_id=key, location_id=home, residence_location_id=home,
        strength=55, constitution=58, intelligence=47, dexterity=50, wisdom=52, charisma=46,
        skills={"Swordsmanship": 2, skill: 3}, known_languages={language: 45 if key == "mira" else 62},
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
    world = campaign_world()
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

    sim.advance_days(15)
    for key, _, target in JOURNEYS:
        actor = world.get_character_by_id(key)
        if actor is None or world.character_presence_location_id(actor) != target:
            raise ValueError("Crossroads courier has not reached the archive")
        holder = AssetRef("character", key)
        world.assets.move_artifact(f"artifact:{target}:lore", holder, holder, operation_id=f"crossroads:letter:{key}",
                                   tick=sim.elapsed_days, reason="recovered")
        _copy_on_arrival(sim, world.assets.artifacts[f"artifact:{target}:lore"])
    sim.advance_days(1)
    for _, _, target in JOURNEYS:
        for route in world.get_routes_for_site(target):
            world.apply_route_blocked_change(route.route_id, True, recording=sim._world_change_recording())
    sim.advance_days(14)
    return sim


def opening_repairs(sim: Simulator) -> list[RepairForecast]:
    """Offer home roads and any other routes the couriers actually inspected."""
    world = sim.world
    carrier = next((actor for actor, resource, source, quantity in cargo_options(world)
                    if actor.char_id == "mira" and resource == "moon_silver"
                    and source == "site" and quantity >= ROAD_SILVER), None)
    if carrier is None or sim.adventure_steps_per_year <= 0:
        return []
    _, eligible = cargo_destinations(world, carrier, "moon_silver", ROAD_SILVER)
    plans = [order for _, home, target in JOURNEYS
             for order in eligible if order.destination == home and order.other_end == target]
    for order in surveyed_orders(world):
        if order in eligible and order not in plans:
            plans.append(order)
    return [sim.preview_road_repair(carrier, order) for order in plans]


def can_revisit_opening(sim: Simulator) -> bool:
    """Use the two letters and actual waiting parties, including after a save or a survey."""
    ledger = sim.world.assets
    for key, _, site in JOURNEYS:
        if f"crossroads:letter:{key}" not in ledger.operations:
            return False
        letter = ledger.artifacts.get(f"artifact:{site}:lore")
        if not letter or letter.custodian != AssetRef("character", key):
            return False
    if sim.get_pending_adventure_choices():
        return False
    waiting = {(p.character_id, p.home_id, p.site_id) for plan in opening_repairs(sim) for p in plan.waiting}
    return all(courier in waiting for courier in JOURNEYS)


def _survey_id(sim: Simulator, order: RepairOrder) -> str | None:
    home_road = any(order.destination == home and order.other_end == target for _, home, target in JOURNEYS)
    report = None if home_road else surveyed_orders(sim.world).get(order)
    return report.record_id if report else None


def opening_work_orders(sim: Simulator, plans: list[RepairForecast]) -> list[SurveyRepair]:
    """Only quote the surveyed alternatives Mira can fund from her own depot stock."""
    available = {offer.forecast.order: offer for offer in surveyed_repairs(sim)
                 if offer.carrier_id == "mira" and offer.source_kind == "site"}
    return [available[plan.order] for plan in plans if plan.order in available
            and _survey_id(sim, plan.order) == available[plan.order].survey_id]


def opening_hazards(sim: Simulator, plan: RepairForecast) -> WorkHazards:
    carrier = sim.world.get_character_by_id("mira")
    if not carrier:
        raise ValueError("Missing carrier")
    return repair_hazards(sim, carrier, "site", plan, survey_id=_survey_id(sim, plan.order))


def send_mira(sim: Simulator, order: RepairOrder) -> AdventureRun:
    return sim.start_cargo_transport(
        "mira", order.destination, "moon_silver", ROAD_SILVER, source_kind="site", repair=order,
        survey_id=_survey_id(sim, order),
    )


def crossroads_legacy() -> Simulator:
    """Replay the Tess road, delegate the crossing and ask Tess to rescue Ivo.

    The family, loss and archive visit must arise from the simulation. If the
    opening changes, hand back the playable world where that plan stopped.
    """
    sim = new_crossroads()
    home = next(site for key, site, _ in JOURNEYS if key == "tess")
    order = next((plan.order for plan in opening_repairs(sim) if plan.order.destination == home), None)
    if order is None:
        return sim
    run = send_mira(sim, order)
    days = sim.advance_until_decision(OPENING_DAYS)
    if not sim.resolve_adventure_choice(run.adventure_id):
        return sim
    sim.advance_days(OPENING_DAYS - days)
    rescue = next((p for call in rescue_calls(sim) if call.target_id == "ivo"
                   for p in call.plans if p.leader_id == "tess"), None)
    if rescue is not None:
        start_rescue(sim, rescue)
        sim.advance_years(LEGACY_YEARS)
    return sim


def opening_surveys(sim: Simulator) -> list[StudyOption]:
    choices = study_options(sim)
    return [
        option for reader, home, target in JOURNEYS for option in choices
        if option.reader_id == reader and option.site_id == target
        and option.survey is not None and option.survey.destination != home
    ]
