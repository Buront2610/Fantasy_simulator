"""World events, physical road works and historical evidence drive grammar together."""

from dataclasses import replace

import pytest

from fantasy_simulator.adventure.policy import AdventurePolicyEngine
from fantasy_simulator.adventure.roadwork import available_repairs
from fantasy_simulator.app.campaign import campaign_world
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character import Character
from fantasy_simulator.content.setting_bundle import validate_setting_bundle
from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.language.innovation_rules import LanguageInnovation as Rule
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.inscription_presenter import repair_loan_lines
from fantasy_simulator.ui.presenters import LanguagePresenter
from fantasy_simulator.world import World
from fantasy_simulator.world_history.retention import compact_world_history
from fantasy_simulator.world_language.inscriptions import grammar_for
from tests.test_adventure_cargo import finish


LOAN = Rule("route_reopened", "borrowing", 3, {"root_key": "road"})
CLAUSE = Rule("route_reopened", "syntax", 3, {"parameter": "clause_order"})
BRIDGE = Rule("route_reopened", "lexical", 3, {"modifier": "stone", "head": "road", "root_key": "bridge"})
BIND = Rule("route_reopened", "morphology", 3, {"morpheme_key": "PL"})


def configured(*rules):
    world = World()
    bundle = world.setting_bundle
    bundle.world_definition.language_innovations = list(rules)
    world.apply_setting_bundle(bundle)
    return world


def reopen(world, route="route_002"):
    assert world.apply_route_blocked_change(route, True)
    return world.apply_route_blocked_change(route, False)


def innovations(world):
    return [event for event in world.language_evolution_history if event.kind != "sound"]


@pytest.mark.parametrize("rules", [
    [LOAN, LOAN], [replace(LOAN, trigger="war_declared")], [replace(CLAUSE, trigger="route_blocked")],
    [replace(BIND, language_key="ghost")], [replace(BIND, min_interval_years=False)],
    [replace(LOAN, min_interval_years=0)], [replace(BRIDGE, payload=dict(BRIDGE.payload, modifier="missing"))],
    [replace(BRIDGE, payload=dict(BRIDGE.payload, modifier="bridge"))],
    [replace(LOAN, payload={"root_key": "gate", "unknown": "gate"})],
    [replace(BIND, payload={"morpheme_key": "unknown"})], [replace(CLAUSE, payload={"parameter": "unknown"})],
    [replace(LOAN, kind="fork")], [replace(BRIDGE, trigger="unknown")],
])
def test_bundle_rejects_invalid_or_recursive_changes(rules):
    bundle = World().setting_bundle
    bundle.world_definition.language_innovations = rules
    with pytest.raises(ValueError, match="innovation"):
        validate_setting_bundle(bundle, source="test")


@pytest.mark.parametrize("field,value", [
    ("min_interval_years", "2"), ("min_interval_years", True), ("language_key", None),
    ("payload", [1]), ("payload", {"root_key": 9}), ("bogus_field", "road"),
])
def test_rule_loader_rejects_coercion_and_silent_typos(field, value):
    with pytest.raises(ValueError):
        Rule.from_dict({**LOAN.to_dict(), field: value})


def test_contact_applies_rules_in_stable_order_after_sound_and_uses_attested_donor_forms():
    world = configured(CLAUSE, BRIDGE, BIND, LOAN)
    old_order = grammar_for(world).syntax("khazic").clause_order
    opening = reopen(world)
    edits = innovations(world)
    assert [edit.kind for edit in edits] == ["borrowing", "lexical", "morphology", "syntax"]
    assert all(edit.cause_event_id == opening.record_id and edit.language_key == "khazic" for edit in edits)
    assert edits[0].payload["source_language_key"] == "sindral"
    assert edits[0].payload["source_form"] == "im"
    grammar = grammar_for(world)
    assert grammar.lexeme("khazic", "bridge").surface == grammar.compound("khazic", "stone", "road").surface
    assert edits[2].payload == {"morpheme_key": "PL", "position": "suffix", "form": "thuk"}
    assert grammar.syntax("khazic").clause_order == grammar.syntax("sindral").clause_order != old_order
    assert world.apply_language_evolution_from_event(opening) is None
    assert innovations(world) == edits
    assert all(str(world.year) in LanguagePresenter._format_evolution_record(edit.to_dict()) for edit in edits)
    restored = World.from_dict(world.to_dict())
    assert restored.setting_bundle.world_definition.language_innovations == [CLAUSE, BRIDGE, BIND, LOAN]
    assert innovations(restored) == edits
    assert grammar_for(restored).utterance("khazic", "gate_closed", year=world.year) == grammar.utterance(
        "khazic", "gate_closed", year=world.year,
    )


def test_only_actual_contact_can_supply_a_donor_and_the_default_needs_a_repair():
    world = configured(LOAN, CLAUSE)
    reopen(world, "route_001")  # Both sides speak Khazic.
    assert innovations(world) == []
    for world in (configured(), World()):
        reopen(world)
        assert innovations(world) == []
        restored = World.from_dict(world.to_dict())
        assert restored.setting_bundle.world_definition.language_innovations == (
            world.setting_bundle.world_definition.language_innovations
        )


def test_cadence_is_per_language_and_kind_and_survives_reload_without_any_sound_change(monkeypatch):
    world = configured(LOAN, replace(BIND, trigger="route_blocked"))
    monkeypatch.setattr(world.language_engine, "derive_evolution_record", lambda *args, **kw: None)
    opening = reopen(world)
    assert [edit.kind for edit in innovations(world)] == ["morphology", "borrowing"]
    assert world.apply_language_evolution_from_event(opening) is None
    restored = World.from_dict(world.to_dict())
    monkeypatch.setattr(restored.language_engine, "derive_evolution_record", lambda *args, **kw: None)
    restored.advance_time(2)
    reopen(restored, "route_003")
    assert len(innovations(restored)) == 2
    reopen(restored, "route_006")
    assert any(edit.language_key == "quenic" and edit.kind == "borrowing" for edit in innovations(restored))
    restored.advance_time(1)
    reopen(restored, "route_003")
    loans = [e for e in innovations(restored) if e.language_key == "khazic" and e.kind == "borrowing"]
    assert [e.year for e in loans] == [world.year, world.year + 3]
    assert loans[-1].payload["source_language_key"] == "quenic"
    assert len([e for e in innovations(restored) if e.language_key == "khazic" and e.kind == "morphology"]) == 1
    assert innovations(World.from_dict(restored.to_dict())) == innovations(restored)


def test_specific_language_rule_wins_in_either_order_and_does_not_perturb_sound_rng():
    override = replace(LOAN, language_key="khazic", payload={"root_key": "gate"})
    for rules in ((LOAN, override), (override, LOAN)):
        world = configured(*rules)
        reopen(world)
        assert [edit.payload["root_key"] for edit in innovations(world)] == ["gate"]
    derive = world.language_engine.derive_evolution_record
    for year in range(world.year, world.year + 5):
        change = Change(world.year, "khazic", kind="lexical", payload={"root_key": "gate", "form": "bet"})
        assert derive("khazic", year=year, evolution_history=[change]) == derive(
            "khazic", year=year, evolution_history=[],
        )


def test_unrecorded_backdated_or_future_events_cannot_pollute_typed_history(monkeypatch):
    world = configured(LOAN)
    opening = reopen(world)
    before = list(world.language_evolution_history)
    for delta in (-1, 1):
        event = replace(opening, year=world.year + delta, record_id=f"moved-{delta}")
        assert world.apply_language_evolution_from_event(event) is None
    world.advance_time(3)
    monkeypatch.setattr(world.language_engine, "derive_evolution_record", lambda *args, **kw: None)
    event = replace(opening, year=world.year, record_id="unrecorded")
    assert world.apply_language_evolution_from_event(event) is None
    assert innovations(world) == [edit for edit in before if edit.kind != "sound"]
    assert innovations(World.from_dict(world.to_dict())) == innovations(world)


@pytest.mark.parametrize("damage", ["missing", "closed", "unpaid", "duplicate", "other_road"])
def test_innovation_requires_one_attested_contact_even_in_the_same_year(damage):
    world = configured(LOAN)
    opening = reopen(world)
    other = reopen(world, "route_007")
    data = world.to_dict()
    history = data["language_evolution_history"]
    change = next(item for item in history if item["cause_event_id"] == opening.record_id
                  and item.get("kind") == "borrowing")
    if damage == "missing":
        change["cause_event_id"] = "missing"
    elif damage == "closed":
        change["cause_event_id"] = next(e.record_id for e in world.event_records if e.kind == "route_blocked")
    elif damage == "unpaid":
        change["cause_key"] = "road_repaired"
    elif damage == "other_road":
        change["cause_event_id"] = other.record_id
    else:
        history.insert(history.index(change), dict(change))
    with pytest.raises(ValueError, match="Language innovation|Language borrowing"):
        World.from_dict(data)


def test_invalid_innovation_cannot_be_saved_or_reassigned_by_a_bundle_edit():
    world = configured(LOAN)
    reopen(world)
    bundle = world.setting_bundle
    destination = next(site for site in bundle.world_definition.site_seeds if site.location_id == "loc_thornwood")
    destination.language_key = "khazic"
    with pytest.raises(ValueError, match="Language borrowing|Language innovation"):
        world.apply_setting_bundle(bundle)
    assert World.from_dict(world.to_dict())
    innovations(world)[0].cause_event_id = "missing"
    with pytest.raises(ValueError, match="Language innovation"):
        world.to_dict()


def test_real_repair_teaches_the_delivery_side_and_links_the_adventure_after_compaction(monkeypatch):
    world = World()
    origin, destination = "loc_ashenvale", "loc_thornwood"
    hero = Character("Carrier", 25, "Female", "Human", "Warrior", char_id="carrier", location_id=origin)
    world.add_character(hero)
    sim = Simulator(world, seed=23, adventure_steps_per_year=360)
    world.assets.seed_site(origin)
    owner, site = AssetRef("character", hero.char_id), AssetRef("site", origin)
    world.assets.transfer_stock("moon_silver", site, site, owner, site, 10, operation_id="claim", tick=0)
    monkeypatch.setattr(sim.rng, "random", lambda: 0.9)
    monkeypatch.setattr(AdventurePolicyEngine, "compute_injury_chance", lambda *_: 0)
    world.apply_route_blocked_change("route_002", True, recording=sim._world_change_recording())
    order, = available_repairs(world, [destination])
    run = sim.start_cargo_transport(hero.char_id, destination, "moon_silver", 3, source_kind="site", repair=order)
    finish(sim, run)
    loan, = innovations(world)
    assert loan.language_key == "sindral" and loan.payload["source_language_key"] == "khazic"
    assert loan.cause_key == "road_repaired" and loan.payload["root_key"] == "road"
    assert world.get_event_by_id(loan.cause_event_id).kind == "route_reopened"
    compact_world_history(world, max_event_records=1, recent_years=0)
    restored = Simulator.from_dict(sim.to_dict()).world
    assert innovations(restored) == [loan]
    locale = get_locale()
    try:
        for key, meaning in (("ja", "道"), ("en", "road")):
            set_locale(key)
            line, = repair_loan_lines(restored, run.adventure_id)
            assert meaning in line and loan.payload["form"] in line and loan.payload["source_form"] in line
            assert not repair_loan_lines(restored, "another")
    finally:
        set_locale(locale)


@pytest.mark.parametrize(("kind", "field", "unattested"), [
    ("borrowing", "form", "fabricated"),
    ("borrowing", "root_key", "bridge"),
    ("syntax", "value", "SOV"),
    ("morphology", "form", "lib"),
    ("morphology", "position", "prefix"),
    ("lexical", "form", "fake"),
])
def test_history_checks_the_outcome_against_the_attested_stages(kind, field, unattested):
    world = configured(CLAUSE, BRIDGE, BIND, LOAN)
    reopen(world)
    change, = (edit for edit in innovations(world) if edit.kind == kind)
    assert change.payload[field] != unattested
    data = world.to_dict()
    broken, = (item for item in data["language_evolution_history"] if item.get("kind") == kind)
    broken["payload"][field] = unattested
    with pytest.raises(ValueError, match="innovation|compound"):
        World.from_dict(data)

    change.payload[field] = unattested
    with pytest.raises(ValueError, match="innovation|compound"):
        world.to_dict()


def test_the_trigger_must_support_its_recorded_kind():
    world = configured(CLAUSE)
    reopen(world)
    edit, = innovations(world)
    edit.cause_event_id = world.get_events_by_kind("route_blocked")[0].record_id
    edit.cause_key = "route_blocked"
    with pytest.raises(ValueError, match="innovation"):
        world.to_dict()


def test_compounds_keep_their_parts_when_the_author_replaces_the_rule():
    world = configured(CLAUSE, LOAN, BRIDGE, BIND)
    reopen(world)
    reopen(world, "route_007")
    bundle = world.setting_bundle
    bundle.world_definition.language_innovations = []
    world.apply_setting_bundle(bundle)
    data = world.to_dict()
    changes = [r for r in data["language_evolution_history"] if r.get("kind") == "lexical"]
    assert changes
    for change in changes:
        assert change["payload"]["modifier"] == "stone" and change["payload"]["head"] == "road"
    assert World.from_dict(data).to_dict() == data

    old = changes[0]["payload"]
    del old["head"]
    with pytest.raises(ValueError, match="compound"):
        World.from_dict(data)
    del old["modifier"]
    assert World.from_dict(data).to_dict() == data  # pre-recipe entry


def test_attested_order_is_compared_before_later_same_year_contact():
    world = configured(CLAUSE, LOAN, BIND)
    reopen(world)
    edit = next(c for c in innovations(world) if c.kind == "syntax")
    from fantasy_simulator.language.state import LanguageEvolutionRecord
    world.language_evolution_history.append(LanguageEvolutionRecord(
        world.year, "sindral", kind="syntax", payload={"parameter": "clause_order", "value": "SOV"},
    ))
    assert grammar_for(world).syntax("sindral").clause_order != edit.payload["value"]
    assert World.from_dict(world.to_dict()).to_dict() == world.to_dict()


def test_campaign_contacts_affect_the_market_without_erasing_differences_in_word_order():
    world = campaign_world()
    old = campaign_world(reference=None)
    assert [rule.trigger for rule in old.setting_bundle.world_definition.language_innovations] == ["road_repaired"]
    market = "aethic_common"
    original = grammar_for(world).utterance(market, "market_record", year=world.year)
    contacts = []
    for state in (world, old):
        reopen(state)
        contacts.append(reopen(state, "route_014"))
        assert state.apply_era_shift("age_of_tides")
    assert not innovations(old)
    edits = innovations(world)
    assert {edit.kind for edit in edits} == {"borrowing", "morphology", "lexical"}
    loan, = [edit for edit in edits if edit.kind == "borrowing"]
    assert loan.language_key == market and loan.payload["root_key"] == "salt"
    assert loan.payload["source_language_key"] == "orcish_steppe"
    assert loan.cause_event_id == contacts[0].record_id
    compound, = [edit for edit in edits if edit.kind == "lexical"]
    assert (compound.payload["modifier"], compound.payload["head"]) == ("merchant", "hall")
    assert world.get_event_by_id(compound.cause_event_id).kind == "era_shifted"
    marker, = [edit for edit in edits if edit.kind == "morphology"]
    assert marker.payload["morpheme_key"] == "PL"
    assert world.get_event_by_id(marker.cause_event_id).kind == "route_blocked"
    grammar = grammar_for(world)
    assert grammar.utterance(market, "market_record", year=world.year, cursor=0) == original
    assert grammar.utterance(market, "market_record", year=world.year).surface != original.surface
    compact_world_history(world, max_event_records=1, recent_years=0)
    restored = World.from_dict(world.to_dict())
    assert innovations(restored) == edits
    assert all(restored.get_event_by_id(e.cause_event_id) for e in edits)


@pytest.mark.parametrize("rule", [LOAN, CLAUSE, BRIDGE, BIND])
def test_changing_the_language_inventory_cannot_erase_an_attested_change(rule):
    world = configured(rule)
    reopen(world)
    assert len(innovations(world)) == 1
    before = world.to_dict()
    proposal = world.setting_bundle
    other = next(lang for lang in proposal.world_definition.languages if lang.language_key == "sindral")
    other.seed_syllables.append("mor")
    with pytest.raises(ValueError, match="grammar history"):
        world.apply_setting_bundle(proposal)
    assert world.to_dict() == before
    assert innovations(World.from_dict(before)) == innovations(world)
