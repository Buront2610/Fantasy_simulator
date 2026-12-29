"""A doctor, a donor and a courier share a deadline, never a duplicated dose."""

from copy import deepcopy
from dataclasses import replace
import re

import pytest

from fantasy_simulator.app.medicine import (
    medicine_hazard, medicine_plans, medicine_status, prospective_patients, request_medicine, start_medicine_plan,
)
from fantasy_simulator.app.medicine_opening import DUE_DAYS, MONASTERY, TOWN, new_medicine
from fantasy_simulator.assets.medicine import INGREDIENT
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character_model.death_resolution import mark_character_dead
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_crossroads import start_crossroads
from fantasy_simulator.ui.screen_medicine import play_medicine, transport_menu
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_decisions import _ctx

OWNER = AssetRef("character", "selka")
COURIER = AssetRef("character", "luin")
HOME = AssetRef("site", MONASTERY)


def _request(sim):
    request, = sim.world.get_events_by_kind("medicine_requested")
    return request


def _options(sim):
    return medicine_plans(sim, _request(sim).record_id)


def _parcel(sim):
    return {holder: count for (stock, owner, holder), count in sim.world.assets.stocks.items()
            if stock == INGREDIENT and owner == OWNER}


def _send(index=2):
    sim = new_medicine()
    run = start_medicine_plan(sim, _options(sim)[index])
    return sim, run


def test_quotes_are_non_binding_and_no_second_deadline():
    sim = new_medicine()
    before = deepcopy(sim.to_dict())
    repair, swift, courier, regular = _options(sim)
    assert [q.arrival for q in (repair, swift, courier, regular)] == [12, 20, 20, 23]
    assert repair.repair and repair.builder_id == courier.carrier_id == "luin"
    assert swift.order.swift and not regular.order.swift
    assert len(repair.travel.route) == 2 and len(courier.travel.route) == 4
    assert medicine_hazard(sim, swift) > medicine_hazard(sim, courier)
    assert _parcel(sim) == {HOME: 1}
    assert sim.to_dict() == before
    sim.advance_days(1)
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError, match="no longer current"):
        start_medicine_plan(sim, courier)
    with pytest.raises(ValueError):
        request_medicine(sim, "rowan", 90)
    assert sim.to_dict() == before
    sim.advance_days(DUE_DAYS)
    assert not _options(sim) and not prospective_patients(sim)
    with pytest.raises(ValueError):
        request_medicine(sim, "rowan", DUE_DAYS)


def test_open_road_does_not_command_a_shipment():
    sim = new_medicine()
    repair = _options(sim)[0]
    run = start_medicine_plan(sim, repair)
    sim.advance_days(repair.repair_days)
    assert run.objective.status == "completed" and _parcel(sim) == {HOME: 1}
    assert not sim.world.get_events_by_kind("adventure_repaired_crossing")
    assert medicine_status(sim, _request(sim)) == "open"
    fresh = _options(sim)[0]
    assert not fresh.repair and fresh.travel == repair.travel
    start_medicine_plan(sim, fresh)
    sim.advance_days(20)
    crossing, = sim.world.get_events_by_kind("adventure_repaired_crossing")
    event, = sim.world.get_events_by_kind("adventure_medicine_given")
    assert crossing.absolute_day <= event.absolute_day == repair.arrival


def test_entrusted_owner_keeps_title_until_inclusive_deadline(tmp_path):
    sim, run = _send()
    assert _parcel(sim) == {COURIER: 1}
    assert not _options(sim)
    sim.advance_days(19)
    f = str(tmp_path / "eve.json")
    save_simulation(sim, f)
    back = load_simulation(f, restore_locale=False)
    assert back.to_dict() == sim.to_dict()
    assert medicine_status(back, _request(back)) == "traveling"
    assert back.world.get_character_by_id("rowan").injury_status != "none"
    back.advance_days(1)
    sim.advance_days(1)
    assert back.to_dict() == sim.to_dict()
    world = back.world
    assert not _parcel(back)
    event, = world.get_events_by_kind("adventure_medicine_given")
    assert _request(back).record_id in event.cause_event_ids and event.absolute_day == DUE_DAYS
    receipt = world.assets.operations[f"cargo:{run.adventure_id}:deliver"]
    assert receipt["owner"] == OWNER.to_dict() and receipt["holder"] == COURIER.to_dict()
    assert receipt["quantity"] == 1 and receipt["tick"] == DUE_DAYS
    assert receipt["event_id"] == event.record_id
    assert world.get_character_by_id("rowan").injury_status == "none"
    assert event.primary_actor_id == "luin" and event.secondary_actor_ids == ["rowan"]
    back.advance_days(25)
    assert not _options(back) and not _parcel(back)
    assert medicine_status(back, _request(back)) == "given"
    assert sum(op["kind"] == "medicine_used" for op in world.assets.operations.values()) == 1


def test_ordinary_deposit_does_not_treat_a_patient():
    sim = new_medicine()
    regular = _options(sim)[-1]
    sim.start_cargo_transport("selka", TOWN, INGREDIENT, 1, source_kind=regular.source_kind)
    sim.advance_days(50)
    assert _parcel(sim) == {AssetRef("site", TOWN): 1}
    assert not any(e.kind.startswith("adventure_medicine") for e in sim.world.event_records)


@pytest.mark.parametrize("reason", ["absent", "deceased", "recovered", "late"])
def test_failed_delivery_returns_unspent_material_to_the_owner(reason):
    sim, run = _send(3 if reason == "late" else 2)
    sim.advance_days(19)
    patient = sim.world.get_character_by_id("rowan")
    if reason == "absent":
        patient.location_id = MONASTERY
    elif reason == "deceased":
        mark_character_dead(patient, sim.world)
    elif reason == "recovered":
        patient.injury_status = "none"
    sim.advance_days(5)
    event, = sim.world.get_events_by_kind("adventure_medicine_missed")
    assert event.render_params["reason"] == reason
    assert bool(event.tablets) == (reason == "late")
    assert _parcel(sim) == {AssetRef("character", run.character_id): 1}
    assert not any(op["kind"] == "medicine_used" for op in sim.world.assets.operations.values())
    sim.advance_days(25)
    assert _parcel(sim) == {HOME: 1}
    assert run.objective.cargo.state == "returned"
    assert _parcel(Simulator.from_dict(sim.to_dict())) == {HOME: 1}


def test_receipt_failure_also_rolls_back_the_patient(monkeypatch):
    sim, run = _send()
    sim.advance_days(19)
    patient = sim.world.get_character_by_id("rowan")
    before = deepcopy((patient.injury_status, patient.history, sim.world.assets.to_dict()))
    record = sim._record_adventure_step_result
    language = deepcopy(sim.world.language_evolution_history)

    def fail(*args):
        record(*args)
        assert sim.world.language_evolution_history[-1].cause_key == "adventure_medicine_given"
        raise RuntimeError("failed after hand-off")

    monkeypatch.setattr(sim, "_record_adventure_step_result", fail)
    with pytest.raises(RuntimeError, match="hand-off"):
        sim._advance_scheduled_adventures()
    assert (patient.injury_status, patient.history, sim.world.assets.to_dict()) == before
    assert sim.world.language_evolution_history == language
    assert run.objective.cargo.state == "in_transit"
    assert not sim.world.get_events_by_kind("adventure_medicine_given")
    monkeypatch.setattr(sim, "_record_adventure_step_result", record)
    sim._advance_scheduled_adventures()
    assert patient.injury_status == "none" and not _parcel(sim)


@pytest.mark.parametrize("field,value", [
    ("deadline", 21), ("swift", 1), ("patient_id", "selka"), ("request_id", "other"), ("donor_id", "luin"),
])
def test_reject_forged_order_at_departure_and_restore(field, value):
    sim = new_medicine()
    plan = _options(sim)[2]
    before = deepcopy(sim.to_dict())
    with pytest.raises(ValueError):
        sim.start_cargo_transport(plan.carrier_id, TOWN, INGREDIENT, 1, source_kind=plan.source_kind,
                                  medicine=replace(plan.order, **{field: value}))
    assert sim.to_dict() == before
    start_medicine_plan(sim, plan)
    payload = sim.to_dict()
    cargo = payload["world"]["active_adventures"][0]["objective"]["cargo"]
    cargo["medicine"][field] = value
    with pytest.raises(ValueError):
        Simulator.from_dict(payload)


def test_in_transit_requires_physical_custody_even_if_overall_supply_balances():
    sim, _ = _send()
    sim.world.assets.transfer_stock(INGREDIENT, OWNER, COURIER, OWNER, HOME, 1, operation_id="bypass", tick=1)
    with pytest.raises(ValueError, match="entrusted"):
        Simulator.from_dict(sim.to_dict())


@pytest.mark.parametrize("corruption", ["date", "donor", "authorization", "start", "patient", "injury"])
def test_treatment_is_verifiable_even_without_the_expedition(corruption):
    sim, run = _send()
    sim.advance_days(45)
    sim.world.completed_adventures.clear()
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    sim = Simulator.from_dict(sim.to_dict())
    assert medicine_status(sim, _request(sim)) == "given"
    payload = sim.to_dict()
    operations = payload["world"]["assets"]["operations"]
    load = operations[f"cargo:{run.adventure_id}:load"]
    used = operations[f"cargo:{run.adventure_id}:deliver"]
    records = {e["record_id"]: e for e in payload["world"]["event_records"]}
    if corruption == "date":
        used["tick"] += 1
    elif corruption == "donor":
        used["owner"] = COURIER.to_dict()
    elif corruption == "authorization":
        del records[load["event_id"]]["render_params"]["medicine"]
    elif corruption == "start":
        load["event_id"] = None
    elif corruption == "patient":
        records[used["event_id"]]["secondary_actor_ids"] = ["selka"]
    else:
        records[used["event_id"]]["render_params"]["before"] = "none"
    with pytest.raises(ValueError):
        Simulator.from_dict(payload)


def test_a_healed_wound_is_not_the_next_injury():
    sim, _ = _send()
    sim.advance_days(19)
    sim._record_world_event("Recovery", kind="injury_recovery", primary_actor_id="rowan", location_id=TOWN,
                            summary_key="events.recovered_from_injuries.summary", render_params={"name": "Rowan"})
    patient = sim.world.get_character_by_id("rowan")
    patient.injury_status = "serious"
    sim.advance_days(1)
    event, = sim.world.get_events_by_kind("adventure_medicine_missed")
    assert event.render_params["reason"] == "recovered"
    assert patient.injury_status == "serious"
    sim.advance_days(20)
    original = _request(sim)
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    sim = Simulator.from_dict(sim.to_dict())
    assert medicine_status(sim, original) == "recovered"
    assert "rowan" in [p.char_id for p in prospective_patients(sim)]
    later = request_medicine(sim, "rowan", 7)
    assert later.record_id != original.record_id and medicine_status(sim, later) == "open"


@pytest.mark.parametrize("choice,day,actor", [(1, 12, "selka"), (2, 20, "selka"), (3, 20, "luin"), (4, 23, "selka")])
def test_same_two_originals_in_both_locales(choice, day, actor):
    surfaces = []
    for locale in ("ja", "en"):
        with use_locale(locale):
            answers = [str(choice), "1"] + (["1", "1"] if choice == 1 else []) + [""]
            ctx = _ctx(*answers)
            sim = start_crossroads(["--medicine", "--lang", locale], ctx)
            world = sim.world
            event, = [e for e in world.event_records if e.kind.startswith("adventure_medicine")]
            assert event.absolute_day == day and event.primary_actor_id == actor
            assert event.kind == ("adventure_medicine_missed" if choice == 4 else "adventure_medicine_given")
            assert ctx.out.text.count(event.description) == 1
            assert len({t.language_key for t in event.tablets}) == 2
            texts = [read_text(scribal_grammar(world), t, event.year) for t in event.tablets]
            for text in texts:
                assert "Rowan" in text.surface and actor.title() in text.surface
                assert not re.search(r"[\u3000-\u30ff\u3400-\u9fff]", text.surface)
                assert tr("medicine.rowan") in text.translation(locale)
            surfaces.append([t.surface for t in texts])
    assert surfaces[0] == surfaces[1]


def test_menu_can_resume_a_dispatch_and_then_reopen_the_buried_accounts_without_spoilers():
    sim = new_medicine()
    assert transport_menu(sim, _ctx("2", "3", "2"))
    assert sim.elapsed_days == 0 and _parcel(sim) == {COURIER: 1}
    saved = Simulator.from_dict(sim.to_dict())
    play_medicine(saved, _ctx("1", ""), _request(saved))
    event, = saved.world.get_events_by_kind("adventure_medicine_given")
    saved.world.year += 300
    ctx = _ctx("")
    play_medicine(saved, ctx, _request(saved))
    assert tr("chronicle.locate") in ctx.out.text
    assert event.description not in ctx.out.text and tr("medicine.status.given") not in ctx.out.text
