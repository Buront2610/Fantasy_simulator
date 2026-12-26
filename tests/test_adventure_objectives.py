"""Real rescue trips: knowledge, target changes, transfer, treatment and return."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.adventure import AdventureRun
from fantasy_simulator.adventure import AdventureChoice
from fantasy_simulator.adventure.itinerary import AdventureItinerary
from fantasy_simulator.adventure.objective import AdventureObjective
from fantasy_simulator.adventure.policy import AdventurePolicyEngine
from fantasy_simulator.adventure.schedule import AdventureSchedule
from fantasy_simulator.character import Character
from fantasy_simulator.character_model.death_resolution import mark_character_dead
from fantasy_simulator.character_model.life_stages import can_depart, require_departure
from fantasy_simulator.rumor import Rumor
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_objectives import known_rescue_targets
from fantasy_simulator.simulation.adventure_travel import initialize_itinerary
from fantasy_simulator.world_history.retention import compact_world_history
from tests.test_adventure_routes import expedition, advance_due  # noqa: F401


@pytest.fixture
def rescue_case(expedition, monkeypatch):  # noqa: F811
    sim, run, hero = expedition
    target = Character("Stranded", 30, "Female", "Human", "Mage", char_id="target",
                       location_id="dungeon", residence_location_id="home", injury_status="serious")
    sim.world.add_character(target)
    run.objective = AdventureObjective("rescue", "standard", target.char_id)
    monkeypatch.setattr(AdventurePolicyEngine, "compute_injury_chance", lambda *_: 0)
    return sim, run, hero, target


def finish(sim, run):
    for _ in range(30):
        if run.is_resolved:
            return
        advance_due(sim, run)
    pytest.fail("Rescue did not finish within its finite itinerary")


def test_unharmed_rescuers_still_treat_the_patient(rescue_case, monkeypatch):
    from fantasy_simulator.adventure.combat import AdventureHazardResult

    sim, run, _, target = rescue_case
    monkeypatch.setattr(AdventurePolicyEngine, "compute_injury_chance", lambda *_: 1)
    monkeypatch.setattr("fantasy_simulator.adventure.hazards.resolve_adventure_hazard_combat",
                        lambda *_: AdventureHazardResult(0, "guard", 2, False))
    finish(sim, run)
    facts = [record.kind for record in sim.world.event_records if record.record_id in run.related_event_ids]
    assert facts.count("adventure_encounter") == facts.count("adventure_rescued") == 1
    assert run.objective.status == "completed" and target.location_id == run.origin
    assert target.injury_status == "injured"


def test_rescue_treats_transports_and_remembers_real_target(rescue_case):
    sim, run, hero, target = rescue_case
    initial_supplies = run.schedule.provisions
    finish(sim, run)
    assert run.objective.status == "completed"
    assert target.alive and target.injury_status == "injured"
    assert target.location_id == hero.location_id == "home"
    assert target.active_adventure_id is None
    assert target.residence_location_id == "home"
    assert target.get_relationship(hero.char_id) == hero.get_relationship(target.char_id) == 15
    assert run.schedule.provisions < initial_supplies
    rescued = [record for record in sim.world.event_records if record.kind == "adventure_rescued"]
    assert len(rescued) == 1
    assert target.char_id in rescued[0].secondary_actor_ids
    assert rescued[0].render_params["participant_roles"][target.char_id] == "rescue_target"
    assert any("Stranded" in text for text in target.history)
    assert sim.world.get_location_by_id("dungeon").adventure_reputation == 8
    assert sim.world.get_location_by_id("dungeon").exploration_progress == 0


@pytest.mark.parametrize("change,reason", [("death", "dead"), ("recovery", "recovered"), ("claim", "claimed")])
def test_obsolete_rescue_returns_without_treating(rescue_case, change, reason):
    sim, run, hero, target = rescue_case
    if change == "death":
        target.alive = False
    elif change == "recovery":
        target.injury_status = "none"
    else:
        target.active_adventure_id = "other-rescuer"
    finish(sim, run)
    assert run.objective.status == "invalidated" and run.objective.reason == reason
    assert hero.location_id == "home"
    assert target.location_id == "dungeon"
    assert not any(record.kind == "adventure_rescued" for record in sim.world.event_records)


def test_target_movement_replans_without_teleporting(rescue_case):
    sim, run, hero, target = rescue_case
    target.location_id = "detour"
    advance_due(sim, run)
    assert hero.location_id == "waypoint"
    assert run.destination == "detour"
    assert run.itinerary.active_leg.route_id == "wt"
    assert sim.world.event_records[-1].kind == "adventure_target_moved"
    finish(sim, run)
    assert target.location_id == "home" and run.objective.status == "completed"


def test_rescue_information_requires_witness_or_reachable_rumor(rescue_case):
    sim, run, hero, target = rescue_case
    run.objective = AdventureObjective()
    assert known_rescue_targets(sim.world, hero) == []
    record = sim._record_world_event("injury", kind="adventure_injured", location_id="dungeon",
                                     primary_actor_id=target.char_id, severity=3)
    rumor = Rumor(source_event_id=record.record_id, source_location_id="dungeon", spread_level=1)
    sim.world.rumors.append(rumor)
    assert known_rescue_targets(sim.world, hero) == []
    rumor.spread_level = 2
    assert known_rescue_targets(sim.world, hero) == [(target, record.record_id)]
    hero.update_relationship(target.char_id, -50)
    assert known_rescue_targets(sim.world, hero) == []
    hero.update_relationship(target.char_id, 50)
    sim.world.event_records[-1] = replace(record, kind="meeting")
    assert known_rescue_targets(sim.world, hero) == []


@pytest.mark.parametrize("companions", [False, True])
def test_rescue_transfers_from_previous_adventure_atomically(rescue_case, companions):
    sim, run, hero, target = rescue_case
    members = [target.char_id]
    if companions:
        friend = Character("Friend", 30, "Male", "Human", "Warrior", char_id="friend", location_id="dungeon")
        sim.world.add_character(friend)
        members.append(friend.char_id)
        friend.active_adventure_id = "source"
    source = AdventureRun(target.char_id, target.name, "home", "dungeon", sim.world.year,
                          adventure_id="source", state="exploring", member_ids=members,
                          itinerary=AdventureItinerary("dungeon", visited_destination=True),
                          schedule=AdventureSchedule(10000, 0, 1, 10000, 10000, 10000))
    target.active_adventure_id = source.adventure_id
    sim.world.add_adventure(source)
    run.objective.source_adventure_id = source.adventure_id
    while run.objective.status == "active":
        advance_due(sim, run)
    assert target.active_adventure_id == run.adventure_id
    if companions:
        assert source.member_ids == ["friend"] and source.character_id == "friend"
        assert source.state == "returning" and source.itinerary.active_leg is not None
    else:
        assert source.is_resolved and source.outcome == "rescued"
    loaded = Simulator.from_dict(deepcopy(sim.to_dict()))
    assert loaded.to_dict() == sim.to_dict()
    finish(sim, run)
    assert target.alive and target.location_id == "home"


def test_rescue_failure_rolls_back_target_membership_resources_and_relationship(rescue_case, monkeypatch):
    sim, run, hero, target = rescue_case
    while run.state != "exploring":
        advance_due(sim, run)
    sim.elapsed_days = run.schedule.next_step_tick - 1
    before = deepcopy(sim.to_dict())
    original = sim._record_adventure_step_result

    def fail(*args):
        original(*args)
        raise RuntimeError("rescue record failed")

    with monkeypatch.context() as patch:
        patch.setattr(sim, "_record_adventure_step_result", fail)
        with pytest.raises(RuntimeError, match="rescue record"):
            sim._advance_scheduled_adventures()
    assert sim.to_dict() == before
    assert target.active_adventure_id is None and target.injury_status == "serious"
    loaded = Simulator.from_dict(before)
    sim._advance_scheduled_adventures()
    loaded._advance_scheduled_adventures()
    assert sim.to_dict() == loaded.to_dict()


def test_goal_and_pace_are_independent_of_legacy_policy(rescue_case):
    _, run, hero, _ = rescue_case
    run.objective.pace = "standard"
    run.schedule.segment_mode = "standard"
    engine = AdventurePolicyEngine(run)
    run.policy = "treasure"
    chance = engine.compute_loot_chance([hero])
    run.policy = "rescue"
    assert engine.compute_loot_chance([hero]) == chance
    old = run.to_dict()
    old.pop("objective")
    assert AdventureRun.from_dict(old).objective is None


def test_saved_unknown_rescue_target_is_rejected(rescue_case):
    sim, run, _, _ = rescue_case
    data = sim.to_dict()
    data["characters"] = [row for row in data["characters"] if row["char_id"] != run.objective.target_id]
    with pytest.raises(ValueError, match="unknown rescue target"):
        Simulator.from_dict(data)


def report_and_dispatch(rescue_case):
    sim, old_run, hero, target = rescue_case
    old_run.state = "resolved"
    old_run.objective.status = "failed"
    old_run._clear_member_adventures(sim.world)
    sim.world.complete_adventure(old_run.adventure_id)
    sim.adventure_steps_per_year = 3
    record = sim._record_world_event("injury", kind="adventure_injured", location_id="dungeon",
                                     primary_actor_id=target.char_id, severity=3)
    sim.world.rumors.append(Rumor(source_event_id=record.record_id, source_location_id="dungeon", spread_level=2))
    sim._maybe_start_adventure(year_fraction=1 / 360)
    return sim, sim.world.active_adventures[0], hero, target, record


def test_rescue_departure_preserves_the_patient_and_location_when_switching_locale(rescue_case):
    from fantasy_simulator.world_event.rendering import render_event_record

    sim, run, hero, target, cause = report_and_dispatch(rescue_case)
    departure = sim.world.get_event_by_id(run.related_event_ids[0])
    assert cause.record_id in departure.cause_event_ids
    texts = {render_event_record(departure, lang, strict=True) for lang in ("ja", "en")}
    assert len(texts) == 2
    for text in texts:
        assert target.name in text and hero.name in text and sim.world.location_name("dungeon") in text


def test_report_triggers_real_emergency_departure_and_no_duplicate(rescue_case):
    sim, run, hero, target, record = report_and_dispatch(rescue_case)
    assert run.objective.purpose == "rescue" and run.objective.target_id == target.char_id
    assert run.objective.evidence_event_id == record.record_id
    assert run.schedule.interval_days == 7
    assert known_rescue_targets(sim.world, hero) == []
    finish(sim, run)
    rescued = next(event for event in sim.world.event_records if event.kind == "adventure_rescued")
    assert record.record_id in rescued.cause_event_ids
    assert target.alive and target.location_id == "home"


def test_rescue_report_still_explains_departure_after_rumor_expires_and_target_moves(rescue_case):
    from fantasy_simulator.i18n import tr
    from fantasy_simulator.ui.screen_adventures import _show_adventure_details
    from tests.test_adventure_decisions import _ctx

    sim, run, _, target, record = report_and_dispatch(rescue_case)
    start = sim.world.get_event_by_id(run.related_event_ids[0])
    assert start.kind == "adventure_started" and start.cause_event_ids == [record.record_id]
    assert start.render_params["rescue_target_id"] == target.char_id
    sim.world.rumors.clear()
    target.location_id = "detour"
    advance_due(sim, run)
    assert run.destination == "detour"
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    restored = Simulator.from_dict(sim.to_dict())
    before = restored.to_dict()
    ctx = _ctx(str(len(restored.world.completed_adventures) + 1))
    _show_adventure_details(restored, ctx)
    assert tr("adventure.rescue_report", target=target.name, location=sim.world.location_name("dungeon"),
              year=record.year, month=record.month, day=record.day) in ctx.out.text
    assert sim.world.location_name("detour") in ctx.out.text
    assert before == restored.to_dict()


@pytest.mark.parametrize("damage", ["missing", "wrong_kind", "removed", "wrong_source", "wrong_actor", "wrong_site"])
def test_rescue_evidence_cannot_be_switched_during_transit(rescue_case, damage):
    sim, run, hero, target, event = report_and_dispatch(rescue_case)
    if damage == "wrong_actor":
        event.primary_actor_id = hero.char_id
    elif damage == "wrong_site":
        event.location_id = "detour"
    elif damage == "wrong_source":
        run.objective.source_adventure_id = "missing"
    else:
        run.objective.evidence_event_id = {"missing": "unknown", "wrong_kind": run.related_event_ids[0],
                                           "removed": None}[damage]
    with pytest.raises(ValueError, match="Rescue"):
        sim.to_dict()


def test_original_rescue_payload_can_resume_but_unrelated_report_cannot(rescue_case):
    sim, run, _, target, event = report_and_dispatch(rescue_case)
    data = sim.to_dict()
    key = run.related_event_ids[0]
    start = next(row for row in data["world"]["event_records"] if row["record_id"] == key)
    start["render_params"] = {}
    start["cause_event_ids"] = []
    restored = Simulator.from_dict(data)
    assert restored.world.active_adventures[0].objective.evidence_event_id == event.record_id
    data["world"]["active_adventures"][0]["objective"]["evidence_event_id"] = key
    with pytest.raises(ValueError, match="Rescue evidence"):
        Simulator.from_dict(data)


def test_treatment_requires_extra_supplies(rescue_case):
    sim, run, _, target = rescue_case
    while run.state != "exploring":
        advance_due(sim, run)
    run.schedule.provisions = run.schedule.next_step_tick - run.schedule.last_tick + 1
    advance_due(sim, run)
    assert run.objective.status == "failed" and run.objective.reason == "supplies"
    assert target.active_adventure_id is None and target.injury_status == "serious"


def test_treated_health_survives_old_injury_value_and_reload(rescue_case):
    sim, run, _, target = rescue_case
    while run.objective.status == "active":
        advance_due(sim, run)
    run.injury_status = "dying"
    run.injury_member_id = target.char_id
    target.injury_status = "none"
    loaded = Simulator.from_dict(sim.to_dict())
    restored = loaded.world.get_adventure_by_id(run.adventure_id)
    finish(loaded, restored)
    survivor = loaded.world.get_character_by_id(target.char_id)
    assert survivor.alive and survivor.injury_status == "none"
    assert restored.objective.status == "completed"


def test_transfer_failure_restores_previous_run_and_supplies(rescue_case, monkeypatch):
    sim, run, _, target = rescue_case
    source = AdventureRun(target.char_id, target.name, "home", "dungeon", sim.world.year,
                          adventure_id="source", state="exploring",
                          itinerary=AdventureItinerary("dungeon", visited_destination=True),
                          schedule=AdventureSchedule(10000, 0, 1, 10000, 10000, 10000))
    target.active_adventure_id = source.adventure_id
    sim.world.add_adventure(source)
    run.objective.source_adventure_id = source.adventure_id
    while run.state != "exploring":
        advance_due(sim, run)
    sim.elapsed_days = run.schedule.next_step_tick - 1
    before = deepcopy(sim.to_dict())
    record = sim._record_adventure_step_result

    def fail(*args):
        record(*args)
        raise RuntimeError("transfer failed")

    with monkeypatch.context() as patch:
        patch.setattr(sim, "_record_adventure_step_result", fail)
        with pytest.raises(RuntimeError, match="transfer failed"):
            sim._advance_scheduled_adventures()
    assert sim.to_dict() == before
    assert sim.world.get_adventure_by_id("source") is source and not source.is_resolved
    sim._advance_scheduled_adventures()
    assert source.is_resolved
    assert source.schedule.provisions == 10000 - sim.elapsed_days - 1


@pytest.mark.parametrize("deceased", ["target", "rescuer"])
def test_natural_death_during_return_finishes_objective(rescue_case, deceased):
    sim, run, hero, target = rescue_case
    while run.objective.status == "active":
        advance_due(sim, run)
    mark_character_dead(target if deceased == "target" else hero, sim.world)
    assert run.is_resolved and run.objective.status == "failed"
    assert target.active_adventure_id is None and hero.active_adventure_id is None
    assert target.location_id == hero.location_id == "dungeon"
    loaded = Simulator.from_dict(sim.to_dict())
    assert loaded.world.get_adventure_by_id(run.adventure_id).objective.status == "failed"


@pytest.mark.parametrize("pace,days", [("cautious", 6), ("standard", 4), ("swift", 3)])
def test_base_pace_changes_edge_time_without_free_supplies(rescue_case, pace, days):
    sim, run, _, _ = rescue_case
    run.schedule.interval_days = 4
    run.objective.pace = pace
    initialize_itinerary(sim.world, run, 1)
    assert run.schedule.next_step_tick == 1 + days
    assert run.schedule.deadline_tick == 41
    assert run.schedule.initial_provisions == 40 + 12  # Patient's return at standard pace.


def test_choice_override_expires_back_to_saved_base_pace(rescue_case):
    sim, run, _, _ = rescue_case
    while run.state != "exploring":
        advance_due(sim, run)
    run.objective.pace = "swift"
    run.pending_choice = AdventureChoice("approach", ["proceed_cautiously"], "proceed_cautiously", context="approach")
    run.state = "waiting_for_choice"
    assert sim.resolve_adventure_choice(run.adventure_id, "proceed_cautiously")
    assert run.schedule.segment_mode == "cautious"
    assert run.schedule.next_step_tick - sim.elapsed_days - 1 == 2
    advance_due(sim, run)
    assert run.objective.status == "rescued"
    assert run.schedule.segment_mode == run.objective.pace == "swift"


@pytest.mark.parametrize("status", ["rescued", "completed"])
def test_saved_rescue_success_requires_actual_membership(rescue_case, status):
    _, run, _, _ = rescue_case
    data = run.to_dict()
    data["objective"]["status"] = status
    with pytest.raises(ValueError, match="must belong"):
        AdventureRun.from_dict(data)


@pytest.mark.parametrize("location,expected", [("dungeon", "completed"), ("home", "invalidated")])
def test_leaving_old_party_is_not_the_same_as_returning_home(rescue_case, location, expected):
    sim, run, _, target = rescue_case
    source = AdventureRun(target.char_id, target.name, "home", "dungeon", sim.world.year,
                          adventure_id="old-source", state="resolved", outcome="retreat")
    sim.world.add_adventure(source)
    sim.world.complete_adventure(source.adventure_id)
    run.objective.source_adventure_id = source.adventure_id
    target.location_id = location
    finish(sim, run)
    assert run.objective.status == expected
    if expected == "invalidated":
        assert run.objective.reason == "returned"
    else:
        assert target.location_id == "home" and target.injury_status == "injured"


@pytest.mark.parametrize("residence", ["dungeon", None])
def test_injury_at_home_or_unknown_home_does_not_trigger_expedition(rescue_case, residence):
    sim, run, hero, target = rescue_case
    run.objective = AdventureObjective()
    target.residence_location_id = residence
    hero.location_id = target.location_id  # Witnesses do not turn home care into a rescue trip.
    assert known_rescue_targets(sim.world, hero) == []
    target.residence_location_id = "home"
    assert known_rescue_targets(sim.world, hero) == [(target, None)]


def test_target_returns_home_without_source_adventure(rescue_case):
    sim, run, hero, target = rescue_case
    target.location_id = "home"
    finish(sim, run)
    assert run.objective.status == "invalidated" and run.objective.reason == "returned"
    assert target.injury_status == "serious"
    assert hero.get_relationship(target.char_id) == 0


def test_home_care_does_not_scan_remote_reports(rescue_case, monkeypatch):
    sim, run, hero, target = rescue_case
    run.objective = AdventureObjective()
    target.location_id = target.residence_location_id

    def unnecessary_scan(*_args):
        pytest.fail("No stranded casualties: remote report scan is unnecessary")

    monkeypatch.setattr("fantasy_simulator.simulation.adventure_objectives._received_injury_reports", unnecessary_scan)
    assert known_rescue_targets(sim.world, hero) == []


def test_rescue_handoff_is_retained_through_compaction_and_resume_until_recovery(rescue_case):
    sim, run, hero, target = rescue_case
    target.residence_location_id = "detour"
    target.injury_status = "dying"
    finish(sim, run)
    assert target.injury_status == "serious" and target.location_id != target.residence_location_id
    assert target.care_adventure_id == run.adventure_id
    assert known_rescue_targets(sim.world, hero) == []
    assert not can_depart(target, sim.world)
    with pytest.raises(ValueError, match="aftercare"):
        require_departure(target, sim.world)
    compact_world_history(sim.world, max_completed_adventures=0, max_event_records=0)
    world = Simulator.from_dict(sim.to_dict()).world
    patient = world.get_character_by_id(target.char_id)
    witness = world.get_character_by_id(hero.char_id)
    assert patient.care_adventure_id == run.adventure_id
    assert world.get_adventure_by_id(patient.care_adventure_id).objective.target_id == target.char_id
    patient.injury_status = "dying"
    assert known_rescue_targets(world, witness) == []
    patient.injury_status = "none"
    assert patient.care_adventure_id is None and can_depart(patient, world)
    compact_world_history(world, max_completed_adventures=0)
    assert world.get_adventure_by_id(run.adventure_id) is None
    patient.injury_status = "serious"
    assert known_rescue_targets(world, witness) == [(patient, None)]


@pytest.mark.parametrize("reason", ["death", "move"])
def test_patient_leaving_care_releases_rescue_reference(rescue_case, reason):
    sim, run, _, target = rescue_case
    finish(sim, run)
    assert target.care_adventure_id == run.adventure_id
    if reason == "death":
        mark_character_dead(target, sim.world)
    else:
        target.location_id = "waypoint"
    assert target.care_adventure_id is None
    assert "care_adventure_id" not in target.to_dict()


def test_fallback_location_cannot_validate_a_missing_rescue_handoff(rescue_case):
    sim, run, _, target = rescue_case
    target.injury_status = "dying"
    finish(sim, run)
    assert target.care_adventure_id == run.adventure_id
    saved = sim.to_dict()
    patient = next(row for row in saved["characters"] if row["char_id"] == target.char_id)
    patient["location_id"] = "missing"
    with pytest.raises(ValueError, match="aftercare"):
        Simulator.from_dict(saved)


def test_care_must_reference_the_correct_completed_rescue(rescue_case):
    sim, run, hero, target = rescue_case
    finish(sim, run)
    saved = sim.to_dict()
    patient = next(row for row in saved["characters"] if row["char_id"] == target.char_id)
    patient["care_adventure_id"] = "unknown"
    with pytest.raises(ValueError, match="aftercare"):
        Simulator.from_dict(saved)
    hero.injury_status = "injured"
    hero.care_adventure_id = run.adventure_id
    with pytest.raises(ValueError, match="aftercare"):
        sim.to_dict()


def test_failed_rescue_handoff_keeps_patient_in_party_until_retry(rescue_case, monkeypatch):
    sim, run, _, target = rescue_case
    for _ in range(30):
        leg = run.itinerary.active_leg
        if run.state == "returning" and leg and leg.destination == run.origin:
            break
        advance_due(sim, run)
    else:
        pytest.fail("Missing return leg")
    sim.elapsed_days = run.schedule.next_step_tick - 1
    before = deepcopy(sim.to_dict())
    record = sim._record_adventure_step_result

    def fail(*args):
        record(*args)
        raise RuntimeError("handoff failed")

    with monkeypatch.context() as patch:
        patch.setattr(sim, "_record_adventure_step_result", fail)
        with pytest.raises(RuntimeError, match="handoff failed"):
            sim._advance_scheduled_adventures()
    assert sim.to_dict() == before
    assert target.care_adventure_id is None and target.active_adventure_id == run.adventure_id
    resumed = Simulator.from_dict(before)
    for session in (sim, resumed):
        session._advance_scheduled_adventures()
    assert target.care_adventure_id == run.adventure_id
    assert sim.to_dict() == resumed.to_dict()


def test_only_latest_injury_of_actual_patient_can_trigger_remote_dispatch(rescue_case):
    sim, run, hero, target = rescue_case
    run.objective = AdventureObjective()

    def report(kind, primary, secondary):
        record = sim._record_world_event(kind, kind=kind, location_id="dungeon",
                                         primary_actor_id=primary, secondary_actor_ids=[secondary], severity=3)
        sim.world.rumors.append(Rumor(source_event_id=record.record_id, source_location_id="dungeon", spread_level=2))
        return record.record_id

    report("battle", target.char_id, hero.char_id)
    report("adventure_injured", hero.char_id, target.char_id)
    assert known_rescue_targets(sim.world, hero) == []
    first = report("battle", hero.char_id, target.char_id)
    assert known_rescue_targets(sim.world, hero) == [(target, first)]
    sim._record_world_event("recovery", kind="injury_recovery", location_id="dungeon",
                            primary_actor_id=target.char_id)
    assert known_rescue_targets(sim.world, hero) == []
    next_id = report("adventure_injured", target.char_id, hero.char_id)
    assert known_rescue_targets(sim.world, hero) == [(target, next_id)]
    target.location_id = "waypoint"
    assert known_rescue_targets(sim.world, hero) == []
    target.location_id = "dungeon"
    sim._record_world_event("new injury", kind="condition_worsened", location_id="dungeon",
                            primary_actor_id=target.char_id)
    assert known_rescue_targets(sim.world, hero) == []
