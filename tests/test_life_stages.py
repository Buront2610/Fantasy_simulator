"""Contracts for opt-in development, age scaling and newborn safety."""

import json
import random
from statistics import mean

import pytest

from fantasy_simulator.adventure import AdventureRun, create_adventure_run
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.character import Character
from fantasy_simulator.character_creator import CharacterCreator
from fantasy_simulator.character_model.life_stages import can_depart, can_participate, for_race, life_stages
from fantasy_simulator.content.setting_bundle import (
    RaceDefinition, bundle_from_dict_validated, default_aethoria_bundle, validate_setting_bundle,
)
from fantasy_simulator.events import EventSystem
from fantasy_simulator.events.family import resolve_birth_event
from fantasy_simulator.events.lifecycle import (
    is_character_mature, natural_death_chance, resolve_aging_event, should_record_aging_event,
)
from fantasy_simulator.events.relationships import resolve_relationship_turning_point_event
from fantasy_simulator.events.selection import (
    EVENT_WEIGHTS, _birth_rates, birth_pairs, eligible_random_event_characters, find_romance_pair,
)
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.adventure_objectives import try_start_rescue
from fantasy_simulator.simulation.timeline import cached_natural_death_chance, natural_health_candidates
from fantasy_simulator.ui.screen_cargo import _cargo_options
from fantasy_simulator.ui.screen_roster import _relationship_lines, _relationship_memory_lines
from fantasy_simulator.world import World


@pytest.fixture
def world():
    value = World()
    bundle = value.setting_bundle
    definition = bundle.world_definition
    definition.races = [
        RaceDefinition("Dawn", "", {"wisdom": 100}, lifespan_years=40, maturity_ratio=0.25),
        RaceDefinition("Vale", "", lifespan_years=200, maturity_ratio=0.30, prime_ratio=0.40,
                       middle_ratio=0.70, old_ratio=0.90),
    ]
    definition.lifecycle_reference_lifespan_years = 80
    value.apply_setting_bundle(bundle)
    return value


def actor(world, name, age, race="Dawn", **kwargs):
    person = Character(name, age, "Female", race, "Mage", char_id=name,
                       location_id=next(iter(world.grid.values())).id, **kwargs)
    world.add_character(person)
    return person


def test_unconfigured_bundle_keeps_legacy_draws_and_eligibility():
    world = World()
    definition = world.setting_bundle.world_definition
    encoded = definition.to_dict()
    assert not any(key.startswith("lifecycle_") for key in encoded)
    assert not any(key.endswith("_ratio") for race in encoded["races"] for key in race)
    elf = actor(world, "elf", 0, "Elf")
    assert can_depart(elf, world) and can_participate(elf, world, "meeting")
    assert not is_character_mature(elf, world)
    elf.age = 18
    assert is_character_mature(elf, world)
    assert life_stages(elf, world).age_range(16, 55) == (16, 55)
    expected = random.Random(11)
    for upper in (2, 2, 1, 1):
        expected.randint(0, upper)
    rng = random.Random(11)
    resolve_aging_event(elf, world, rng)
    assert rng.getstate() == expected.getstate()


@pytest.mark.parametrize("value", [0, -1, True, 12, "80", 80.5])
def test_bad_reference_fails_before_bundle_replacement(world, value):
    before = world.setting_bundle.to_dict()
    bundle = world.setting_bundle
    bundle.world_definition.lifecycle_reference_lifespan_years = value
    with pytest.raises(ValueError, match="lifecycle_reference_lifespan_years"):
        world.apply_setting_bundle(bundle)
    assert world.setting_bundle.to_dict() == before


@pytest.mark.parametrize("value", [0, -0.5, 1, True, "0.4", float("nan"), float("inf")])
def test_invalid_maturity_ratio_is_rejected(world, value):
    data = world.setting_bundle.to_dict()
    data["world_definition"]["races"][0]["maturity_ratio"] = value
    with pytest.raises(ValueError, match="maturity_ratio"):
        bundle_from_dict_validated(data, source="test")


@pytest.mark.parametrize("rules", [
    {"typo": "young"}, {"meeting": "typo"}, {"birth": "apprentice"}, {"battle": "child"}, ["old"],
])
def test_invalid_eligibility_rules_are_refused(world, rules):
    data = world.setting_bundle.to_dict()
    data["world_definition"]["lifecycle_minimum_stages"] = rules
    with pytest.raises(ValueError):
        bundle_from_dict_validated(data, source="test")


def test_age_band_order_is_validated(world):
    bundle = world.setting_bundle
    bundle.world_definition.races[0].old_ratio = 0.6
    with pytest.raises(ValueError, match="middle_ratio"):
        validate_setting_bundle(bundle, source="test")


def test_ratio_only_enables_safety_for_whole_roster_without_rate_changes():
    world = World()
    bundle = world.setting_bundle
    next(r for r in bundle.world_definition.races if r.name == "Elf").maturity_ratio = 0.2
    world.apply_setting_bundle(bundle)
    elf, human = actor(world, "elf", 119, "Elf"), actor(world, "human", 17, "Human")
    assert not can_depart(elf, world)
    assert not can_depart(human, world)
    assert life_stages(elf, world).rate == 1
    elf.age += 1
    human.age += 1
    assert can_depart(elf, world) and can_depart(human, world)


@pytest.mark.parametrize("race,adult,random_range,template_range", [
    ("Orc", 14, (12, 41), (15, 30)),
    ("Human", 18, (16, 55), (20, 40)),
    ("Halfling", 30, (26, 89), (33, 65)),
    ("Dwarf", 57, (50, 171), (63, 125)),
    ("Elf", 135, (120, 412), (150, 300)),
])
def test_reference_maturity_never_rounds_down(race, adult, random_range, template_range):
    definition = default_aethoria_bundle().world_definition
    definition.lifecycle_reference_lifespan_years = 80
    stages = for_race(definition, race)
    assert not stages.mature(adult - 1)
    assert stages.mature(adult)
    assert stages.age_range(16, 55) == random_range
    assert stages.age_range(20, 40) == template_range


def test_creation_uses_inherited_lifespan_and_template_with_authored_age_scale(world):
    creator = CharacterCreator(world.setting_bundle)
    rng = random.Random(87)
    population = [creator.create_random(rng=rng) for _ in range(35)]
    assert {p.race for p in population} == {"Dawn", "Vale"}
    for char in population:
        lo, hi = {"Dawn": (8, 27), "Vale": (40, 137)}[char.race]
        assert lo <= char.age <= hi
    bundle = default_aethoria_bundle()
    bundle.world_definition.lifecycle_reference_lifespan_years = 80
    elf = CharacterCreator(bundle).create_from_template("mage", rng=rng)
    assert elf.race == "Elf" and 150 <= elf.age <= 300


def test_two_races_same_age_across_every_ambient_pool(world):
    young = actor(world, "young", 20, "Vale")
    other = actor(world, "other", 20)
    peer = actor(world, "peer", 20)
    for event in (*EVENT_WEIGHTS, "birth"):
        assert eligible_random_event_characters(world.characters, world, event=event) == [other, peer]
    assert find_romance_pair(world.characters, world=world) == (other, peer)
    young.spouse_id, other.spouse_id = other.char_id, young.char_id
    assert birth_pairs(world.characters, world) == []
    young.age = 60
    assert birth_pairs(world.characters, world) == [(young, other)]
    assert _birth_rates([(young, other), (other, peer)], world) == pytest.approx([2 / 3, 2.0])


def test_stage_specific_limits_and_defensive_bundle_copy(world):
    bundle = world.setting_bundle
    rules = {"skill_training": "apprentice", "adventure_leader": "prime", "birth": "middle"}
    bundle.world_definition.lifecycle_minimum_stages = rules.copy()
    world.apply_setting_bundle(bundle)
    bundle.world_definition.lifecycle_minimum_stages.clear()
    trainee = actor(world, "trainee", 30, "Vale")
    assert life_stages(trainee, world).stage(trainee.age) == "apprentice"
    result = EventSystem().generate_random_event([trainee], world, rng=random.Random(3))
    assert result.event_type == "skill_training"
    trainee.age = 60
    assert can_depart(trainee, world)
    assert not can_depart(trainee, world, leader=True)
    assert not can_participate(trainee, world, "birth")
    trainee.age = 80
    assert can_depart(trainee, world, leader=True)
    saved = json.loads(json.dumps(Simulator(world, seed=7).to_dict()))
    restored = Simulator.from_dict(saved)
    assert restored.world.setting_bundle.world_definition.lifecycle_minimum_stages == rules
    assert not can_participate(restored.world.characters[0], restored.world, "birth")


def test_aging_health_and_cache_follow_race_and_bundle_swap(world):
    char = actor(world, "elder", 139, "Vale", constitution=50)
    sim = Simulator(world, seed=7)
    assert natural_health_candidates(sim) == []
    assert resolve_aging_event(char, world).metadata["summary_key"] == "events.aging_middle.summary"
    assert should_record_aging_event(char, world)
    assert natural_death_chance(char, world) == 0
    bundle = world.setting_bundle
    bundle.world_definition.races[1].middle_ratio = 0.5
    world.apply_setting_bundle(bundle)
    assert natural_health_candidates(sim) == [char]
    expected = ((0.7 - 0.5) / 0.5) ** 2 * 0.75
    assert natural_death_chance(char, world) == pytest.approx(1 - (1 - expected) ** (80 / 200))
    daily = natural_death_chance(char, world, year_fraction=1 / 360)
    assert 1 - (1 - daily) ** 360 == pytest.approx(natural_death_chance(char, world))


def test_long_lived_aging_does_not_exhaust_dexterity():
    world = World()
    bundle = world.setting_bundle
    bundle.world_definition.lifecycle_reference_lifespan_years = 80
    world.apply_setting_bundle(bundle)
    elf = actor(world, "elf", 359, "Elf", dexterity=50)
    values = []
    for seed in range(24):
        elf.age, elf.dexterity = 359, 50
        rng = random.Random(seed)
        for _ in range(150):
            resolve_aging_event(elf, world, rng)
        values.append(elf.dexterity)
    assert 26 < mean(values) < 34


def test_newborn_learns_only_from_present_parents_then_can_depart(world):
    first = actor(world, "first", 20, skills={"Tracking": 3}, known_languages={"a": 80})
    second = actor(world, "second", 20, skills={"Spells": 4}, known_languages={"b": 60})
    result = resolve_birth_event(first, second, world, rng=random.Random(15))
    child = world.get_character_by_id(result.affected_characters[0])
    assert child.age == 0 and child.skills == {} and child.known_languages == {}
    assert child.race == "Dawn" and child.wisdom == 100 and child.founder_background is None
    assert len(child.history) == 1
    second.location_id = next(loc.id for loc in world.grid.values() if loc.id != first.location_id)
    for _ in range(5):
        lesson = resolve_aging_event(child, world)
    assert lesson.metadata["summary_key"] == "events.aging_lesson.summary"
    assert lesson.metadata["render_params"]["teacher_id"] == "first"
    assert child.skills == {"Tracking": 1} and child.known_languages == {"a": 40}
    assert not can_depart(child, world)
    restored = Simulator.from_dict(json.loads(json.dumps(Simulator(world, seed=7).to_dict()))).world
    restored_child = restored.get_character_by_id(child.char_id)
    assert restored_child.skills == child.skills and restored_child.known_languages == child.known_languages
    restored.get_character_by_id("second").location_id = first.location_id
    for _ in range(5):
        event = resolve_aging_event(restored_child, restored)
    assert event.metadata["summary_key"] == "events.aging_maturity.summary"
    assert restored_child.known_languages == {"a": 80, "b": 30}
    assert restored_child.skills == {"Tracking": 1} and can_depart(restored_child, restored)


@pytest.mark.parametrize("event", ["battle", "marriage", "birth", "meeting", "journey", "skill_training",
                                   "discovery", "relationship_turning_point"])
@pytest.mark.parametrize("case", ["child", "dead", "dying", "away"])
def test_direct_ineligible_event_is_atomic(world, event, case):
    candidate = actor(world, "candidate", 0 if case == "child" else 20)
    adult = actor(world, "adult", 20)
    if case == "dead":
        candidate.alive = False
    elif case == "dying":
        candidate.injury_status = "dying"
    elif case == "away":
        candidate.active_adventure_id = "working"
    es = EventSystem()
    rng = random.Random(5)
    before = (world.to_dict(), candidate.to_dict(), adult.to_dict(), rng.getstate())
    assert es.generate_random_event([candidate], world, rng) is None
    error = "Life stage" if case == "child" else "unavailable"
    if case == "dead" and event == "birth":
        error = "living parents"
    with pytest.raises(ValueError, match=error):
        if event == "birth":
            resolve_birth_event(adult, candidate, world, rng)
        elif event == "relationship_turning_point":
            resolve_relationship_turning_point_event(adult, candidate, world, rng)
        elif event in ("battle", "marriage", "meeting"):
            getattr(es, "event_" + event)(adult, candidate, world, rng)
        else:
            getattr(es, "event_" + event)(candidate, world, rng)
    assert (world.to_dict(), candidate.to_dict(), adult.to_dict(), rng.getstate()) == before


@pytest.mark.parametrize("event", ["battle", "meeting", "marriage"])
def test_one_person_cannot_play_both_roles_in_a_pair_event(world, event):
    adult = actor(world, "adult", 20)
    rng = random.Random(3)
    before = (adult.to_dict(), rng.getstate())
    with pytest.raises(ValueError, match="distinct"):
        getattr(EventSystem(), "event_" + event)(adult, adult, world, rng)
    assert (adult.to_dict(), rng.getstate()) == before


def test_formation_filters_leader_and_members_before_random_draws(world):
    young = actor(world, "young", 0)
    sim = Simulator(world, seed=2)
    initial = sim.to_dict()
    sim._maybe_start_adventure()
    sim._start_solo_adventure([young])
    sim._start_party_adventure([young])
    with pytest.raises(ValueError, match="Life stage"):
        create_adventure_run(young, world, rng=sim.rng, id_rng=sim.id_rng)
    assert sim.to_dict() == initial
    adult = actor(world, "adult", 20)
    second = actor(world, "second", 20)
    run = AdventureRun(adult.char_id, adult.name, adult.location_id, second.location_id, world.year,
                       member_ids=[adult.char_id, young.char_id])
    with pytest.raises(ValueError, match="Life stage"):
        world.add_adventure(run)
    sim._start_party_adventure([young, adult, second])
    assert set(world.active_adventures[0].member_ids) == {"adult", "second"}
    assert young.active_adventure_id is None


def test_cargo_options_and_direct_request_use_identical_age_policy(world):
    char = actor(world, "child", 0)
    sim = Simulator(world, seed=7)
    site = AssetRef("site", char.location_id)
    owner = AssetRef("character", char.char_id)
    destination = next(loc.id for loc in world.grid.values() if loc.id != char.location_id)
    world.assets.seed_site(char.location_id)
    world.assets.transfer_stock("moon_silver", site, site, owner, site, 1, operation_id="claim", tick=0)
    before = sim.to_dict()
    assert not _cargo_options(world)
    with pytest.raises(ValueError, match="Life stage"):
        sim.start_cargo_transport(char.char_id, destination, "moon_silver", 1, source_kind="site")
    assert sim.to_dict() == before
    char.age = 10
    assert _cargo_options(world) == [(char, "moon_silver", "site", 1)]


def test_rescue_still_accepts_children_as_patients_not_as_rescuers(world):
    child = actor(world, "child", 0)
    patient = actor(world, "patient", 1, injury_status="serious")
    patient.residence_location_id = next(loc.id for loc in world.grid.values() if loc.id != child.location_id)
    sim = Simulator(world, seed=4)
    assert not try_start_rescue(sim, [child])
    adult = actor(world, "adult", 20)
    assert try_start_rescue(sim, [child, adult])
    run = world.active_adventures[0]
    assert run.member_ids == ["adult"] and run.objective.target_id == "patient"


def test_mentor_seniority_uses_reference_years_not_calendar_years(world):
    mentor = actor(world, "mentor", 25)
    student = actor(world, "disciple", 65, "Vale")
    mentor.update_mutual_relationship(student, 90)
    result = resolve_relationship_turning_point_event(mentor, student, world, rng=random.Random(1))
    assert result.event_type == "relationship_mentorship"
    assert mentor.has_relation_tag(student.char_id, "mentor")
    assert student.has_relation_tag(mentor.char_id, "disciple")


def test_rescue_bonus_does_not_turn_a_baby_into_the_rescuer(world):
    person = actor(world, "patient", 20, injury_status="dying")
    baby = actor(world, "infant", 0)
    result = EventSystem().check_dying_resolution(person, world, rng=random.Random(31))
    assert result.event_type == "dying_rescued" and person.injury_status == "serious"
    assert result.affected_characters == [person.char_id]
    assert not baby.relation_tags


def test_an_apprentice_cannot_leak_through_the_pair_fallback(world):
    bundle = world.setting_bundle
    bundle.world_definition.lifecycle_minimum_stages = {"meeting": "apprentice"}
    world.apply_setting_bundle(bundle)
    young = actor(world, "trainee", 5)
    assert can_participate(young, world, "meeting")
    assert EventSystem().generate_random_event([young], world, rng=random.Random(0)) is None
    assert not young.skills and not young.history


def test_language_ceiling_uses_the_same_maturity_boundary_as_activity(world):
    bundle = world.setting_bundle
    race = bundle.world_definition.races[0]
    race.lifespan_years, race.maturity_ratio = 100, 0.14  # binary float product exceeds 14 by one ULP
    world.apply_setting_bundle(bundle)
    first = actor(world, "first", 30, known_languages={"a": 90})
    second = actor(world, "second", 30, known_languages={"a": 30})
    result = resolve_birth_event(first, second, world, rng=random.Random(9))
    child = world.get_character_by_id(result.affected_characters[0])
    rng = random.Random(1)
    for _ in range(14):
        resolve_aging_event(child, world, rng)
    assert can_depart(child, world)
    assert child.known_languages["a"] == 90


def test_health_candidates_follow_mutable_roster_across_a_midyear_save(world):
    char = actor(world, "elder", 31)
    sim = Simulator(world, seed=7)
    assert natural_health_candidates(sim) == [char]
    char.race = "Vale"
    saved = Simulator.from_dict(sim.to_dict())
    assert natural_health_candidates(sim) == natural_health_candidates(saved) == []
    char.race = "Dawn"
    assert natural_health_candidates(sim) == [char]
    char.age = 9
    assert natural_health_candidates(sim) == []
    char.age = 31
    replacement = Character.from_dict(char.to_dict())
    world.characters[:] = [replacement]
    assert natural_health_candidates(sim)[0] is replacement
    replacement.alive = False
    assert natural_health_candidates(sim) == []


def test_health_roll_uses_current_race_and_thresholds_without_growing_per_year(world):
    char = actor(world, "elder", 33)
    sim = Simulator(world, seed=7)
    assert cached_natural_death_chance(sim, char, 1 / 360) > 0.0
    char.race = "Vale"
    assert cached_natural_death_chance(sim, char, 1 / 360) == 0.0
    char.race = "Dawn"
    bundle = world.setting_bundle
    bundle.world_definition.races[0].lifespan_years = 60
    world.apply_setting_bundle(bundle)
    assert cached_natural_death_chance(sim, char, 1 / 360) == 0.0
    for age in range(39, 60):
        char.age = age
        char.constitution = 100 - age
        world.year += 1
        for fraction in (1 / 360, 1 / 365, 0.5):
            expected = natural_death_chance(char, world, year_fraction=fraction)
            assert cached_natural_death_chance(sim, char, fraction) == expected
    assert len(sim._natural_death_chance_cache) == 1
    char.alive = False
    assert natural_health_candidates(sim) == []
    assert not sim._natural_death_chance_cache


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("reverse", [True, False])
def test_mentorship_labels_name_the_other_person_even_when_the_teacher_is_younger(world, lang, reverse):
    teacher = actor(world, "Orla", 25)
    pupil = actor(world, "Sen", 65, "Vale")
    teacher.update_mutual_relationship(pupil, 90)
    sim = Simulator(world, seed=7)
    first, second = (pupil, teacher) if reverse else (teacher, pupil)
    event = resolve_relationship_turning_point_event(first, second, world, rng=random.Random(1))
    assert event.event_type == "relationship_mentorship"
    sim._record_event(event)
    restored = Simulator.from_dict(json.loads(json.dumps(sim.to_dict())))
    with use_locale(lang):
        for game in (sim, restored):
            before = game.to_dict()
            for viewer, peer, role in [(teacher, pupil, "disciple"), (pupil, teacher, "mentor")]:
                person = game.world.get_character_by_id(viewer.char_id)
                label = tr(f"relation_tag_{role}")
                assert f"{peer.name}: {label}" in game.get_character_story(viewer.char_id)
                assert f"[{label}]" in _relationship_lines(game.world, person)[0]
                assert f"{peer.name} [{label}]" in _relationship_memory_lines(game.world, person)[0]
            assert game.to_dict() == before


def test_one_sided_mentorship_does_not_assume_which_way_the_role_points(world):
    student, scholar = actor(world, "Apprentice", 16), actor(world, "Scholar", 38)
    student.add_relation_tag(scholar.char_id, "mentor")
    label = tr("event_type_relationship_mentorship")
    assert f"Scholar: {label}" in student.stat_block()
    assert f"[{label}]" in _relationship_lines(world, student)[0]
    assert f"Scholar: {label}" in Simulator(world, seed=1).get_character_story(student.char_id)
