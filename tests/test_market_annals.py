"""Real journeys leave two grammatically distinct, conserved accounts of the same shipment."""

from copy import deepcopy
import random

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.events import EventSystem
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history


def journey(sim, actor, target):
    class Route(random.Random):
        def choice(self, seq):
            if hasattr(seq[0], "id"):
                return next(x for x in seq if x.id == target)
            return super().choice(seq)

    event = EventSystem().event_journey(actor, sim.world, rng=Route(3))
    return sim._record_event(event, location_id=actor.location_id)


def game(origin="loc_silverbrook"):
    world = campaign_world(2, 1)
    actor = world.characters[0]
    actor.location_id = origin
    actor.name = "セラ"
    actor.job = "Merchant"
    return Simulator(world, seed=1, events_per_year=0, adventure_steps_per_year=0, world_changes_per_year=0)


def delivery():
    sim = game()
    return sim, journey(sim, sim.world.characters[0], "loc_skyveil_monastery")


@pytest.mark.parametrize("origin,target,goods,word", [
    ("loc_silverbrook", "loc_skyveil_monastery", "salt", "塩"),
    ("loc_millhaven", "loc_dusty_crossroads", "bread", "パン"),
    ("loc_ironvein_mine", "loc_skyveil_monastery", "iron", "鉄"),
])
def test_an_actual_merchant_carries_the_markets_first_outbound_lot(origin, target, goods, word):
    sim = game(origin)
    world = sim.world
    actor = world.characters[0]
    event = journey(sim, actor, target)
    batch = event.render_params["consignment"]
    assert batch["goods"] == goods and batch["loads"] == 2
    assert word in render_event_record(event, locale="ja", world=world, strict=True)
    assert "2 loads of " + goods in render_event_record(event, locale="en", world=world, strict=True)
    assert [(t.site_id, t.frame_key) for t in event.tablets] == [
        (origin, "annals_carry_" + goods), (target, "annals_give_" + goods),
    ]
    grammar = scribal_grammar(world)
    for tablet in event.tablets:
        text = read_text(grammar, tablet, event.year)
        assert "Sera" in text.surface and "セラ" not in text.surface
        assert word in text.translation("ja") and goods in text.translation("en")
        assert all(term in text.lines("ja")[2] for term in ("商人", word, "荷", "PL", "GEN", "ACC", "市場"))
    journey(sim, actor, origin)
    assert not journey(sim, actor, target).tablets
    compact_world_history(world, max_event_records=1, recent_years=0)
    saved = sim.to_dict()
    assert Simulator.from_dict(saved).to_dict() == saved
    assert world.get_event_by_id(event.record_id).tablets == event.tablets


def test_market_records_follow_the_site_language_and_can_be_deciphered_after_three_centuries():
    sim, event = delivery()
    world = sim.world
    first, second = event.tablets
    assert (first.language_key, second.language_key) == ("aethic_common", "quenic")
    world.year += 300
    reader = world.characters[1]
    reader.location_id = second.site_id
    reader.known_languages = {"orcish_steppe": 90}
    key = Key(event.record_id, second.site_id)
    excavate(sim, next(plan for plan in excavation_options(sim, reader.char_id) if plan.key == key))
    for _ in range(10):
        reading = preview(sim, key, reader.char_id)
        if reading.choices:
            assert reading.infer_role() == reading.answer
        note = study(sim, key, reader.char_id, reading.infer_role()).render_params["chronicle"]
        if note["published"]:
            break
    restored = Simulator.from_dict(sim.to_dict())
    publication = Archive.current(restored.world).published[key]
    assert {"merchant", "load", "salt", "give", "market"} <= publication.render_params["chronicle"]["words"].keys()


def test_ordinary_travel_and_legacy_settings_do_not_create_a_delivery():
    for legacy in (False, True):
        sim = game()
        actor = sim.world.characters[0]
        if legacy:
            bundle = sim.world.setting_bundle
            bundle.world_definition.regional_annals = False
            sim.world.apply_setting_bundle(bundle)
        else:
            actor.job = "Warrior"
        event = journey(sim, actor, "loc_skyveil_monastery")
        assert "consignment" not in event.render_params and not event.tablets


@pytest.mark.parametrize("damage", ["remove", "count", "route", "split", "invalid_flag"])
def test_markets_reject_partial_or_forged_shipments(damage):
    sim, _ = delivery()
    state = deepcopy(sim.to_dict())
    record = state["world"]["event_records"][-1]
    if damage == "remove":
        del record["render_params"]["consignment"]
    elif damage == "count":
        record["render_params"]["consignment"]["loads"] = 2.0
    elif damage == "route":
        record["render_params"]["consignment"]["route"] = "route_002"
    elif damage == "split":
        record["tablets"].pop()
    else:
        state["world"]["setting_bundle"]["world_definition"]["regional_annals"] = 1
    with pytest.raises(ValueError):
        Simulator.from_dict(state)
