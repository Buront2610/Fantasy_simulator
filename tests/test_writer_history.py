"""Follow the same witnesses in ordinary play, on screen and through the headless service."""

from copy import deepcopy

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.archive_visits import archive_visits
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.app.inscription_studies import study_options
from fantasy_simulator.app.writers import follow_writer, writer_history, writers
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_crossroads import play_opening
from fantasy_simulator.ui.screen_studies import show_studies
from tests.test_adventure_decisions import _ctx


def _history_slot(sim):
    return str(len(study_options(sim)) + bool(archive_visits(sim)) + 1)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_watching_an_author_requires_explicit_time_and_matches_the_same_unattended_days(locale):
    with use_locale(locale):
        sim = new_crossroads()
        play_opening(sim, _ctx("1", "4"))
        before = deepcopy(sim.to_dict())
        slot = _history_slot(sim)
        assert list(writers(sim)) == ["tess", "ivo"]
        ctx = _ctx(slot, "1", "101", "x", "")
        assert not show_studies(sim, ctx)
        assert tr("invalid_input") in ctx.out.text
        assert tr("writer.risk") in ctx.out.text
        assert sim.to_dict() == before

        history = writer_history(sim, "tess")
        assert {"adventure_repaired_crossing", "adventure_road_repaired"} <= {e.kind for e in history.events}
        assert not any(e.kind == "adventure_road_repaired" for e in writer_history(sim, "ivo").events)
        api = FantasyAppService(sim)
        query = api.handle_command({"command": "get_writer_history", "writer_id": "tess"})
        assert query.data["record_ids"] == [e.record_id for e in history.events]
        assert query.data["days_advanced"] == 0
        query.data["record_ids"].clear()
        assert sim.to_dict() == before

        screen = Simulator.from_dict(deepcopy(before))
        control = Simulator.from_dict(deepcopy(before))
        assert show_studies(screen, _ctx(slot, "1", "1"))
        data = api.handle_command({
            "command": "follow_writer", "writer_id": "tess", "max_years": 1, "automatic": True,
        }).data
        assert data["days_advanced"] == sim.world.days_per_year
        control.advance_years(1)
        assert screen.to_dict() == sim.to_dict() == control.to_dict()


@pytest.mark.parametrize("invalid", [
    {"max_years": 0}, {"max_years": 101}, {"max_years": True}, {"max_years": 1.0},
    {"writer_id": "mira"}, {"automatic": False}, {"automatic": 1}, {"extra": 0},
])
def test_invalid_writer_or_consent_is_side_effect_free(invalid):
    sim = new_crossroads()
    before = deepcopy(sim.to_dict())
    api = FantasyAppService(sim)
    with pytest.raises(ValueError):
        api.handle_command({"command": "follow_writer", "writer_id": "ivo", "max_years": 1,
                            "automatic": True, **invalid})
    assert sim.to_dict() == before


def test_already_pending_choice_cannot_be_bypassed_by_following_a_writer():
    sim = new_crossroads()
    play_opening(sim, _ctx("1", ""))
    assert sim.get_pending_adventure_choices()
    before = deepcopy(sim.to_dict())
    assert not show_studies(sim, _ctx("1", "1", "1"))
    with pytest.raises(ValueError):
        follow_writer(sim, "tess", 1)
    assert sim.to_dict() == before


def test_stop_on_the_day_of_death_and_do_not_grant_a_visit_or_invent_a_child(monkeypatch):
    sim = new_crossroads()
    play_opening(sim, _ctx("1", "4"))
    original = sim._run_day
    day = sim.elapsed_days + 3

    def with_loss(month, date):
        original(month, date)
        if sim.elapsed_days + 1 == day:
            from fantasy_simulator.character_model.death_resolution import mark_character_dead

            actor = sim.world.get_character_by_id("tess")
            mark_character_dead(actor, sim.world)
            sim._record_world_event("death", kind="death", primary_actor_id="tess", location_id=actor.location_id)

    monkeypatch.setattr(sim, "_run_day", with_loss)
    assert follow_writer(sim, "tess", 5) == 3
    assert sim.elapsed_days == day
    sim = Simulator.from_dict(sim.to_dict())
    before = deepcopy(sim.to_dict())
    history = writer_history(sim, "tess")
    assert not history.writer.alive and not history.living_children
    assert history.events[-1].kind == "death"
    assert all(sim.world.get_event_by_id(v.note_id).primary_actor_id == "tess" for v in history.visits)
    assert not sim.world.get_events_by_kind("archive_consulted")
    ctx = _ctx(_history_slot(sim), "1", "")
    assert not show_studies(sim, ctx)
    assert tr("writer.no_children") in ctx.out.text
    with pytest.raises(ValueError):
        follow_writer(sim, "tess", 5)
    assert sim.to_dict() == before


def test_writer_retains_personal_rescues_without_appropriating_companions_or_unknown_heirs():
    from fantasy_simulator.world_history.retention import compact_world_history

    sim = new_crossroads()
    world = sim.world
    world.get_character_by_id("ivo").add_relation_tag("absent", "child")
    rescue = sim._record_world_event(
        "rescue", kind="adventure_rescued", primary_actor_id="mira", secondary_actor_ids=["tess", "ivo"],
        render_params={"target_id": "ivo"},
    )
    crossing = sim._record_world_event("crossing", kind="adventure_repaired_crossing", primary_actor_id="ivo")
    sim._record_world_event("newer", kind="meeting")
    assert writer_history(sim, "ivo").living_children == ()
    assert rescue not in writer_history(sim, "tess").events
    world.year += 30
    compact_world_history(world, max_event_records=1, recent_years=0)
    events = writer_history(sim, "ivo").events
    assert rescue in events and crossing in events


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_only_the_patient_and_leader_share_the_two_dates_after_a_reload(locale):
    from fantasy_simulator.ui.screen_roster import _relationship_history_lines, _relationship_memory_lines
    from fantasy_simulator.ui.screen_studies import print_writer_history

    with use_locale(locale):
        sim = new_crossroads()
        first = sim._record_world_event(
            "outbound rescue", kind="adventure_rescued", primary_actor_id="tess", secondary_actor_ids=["mira", "ivo"],
            render_params={"target_id": "ivo"},
        )
        sim.advance_days(1)
        second = sim._record_world_event(
            "return rescue", kind="adventure_rescued", primary_actor_id="ivo", secondary_actor_ids=["mira", "tess"],
            location_id=sim.world.get_character_by_id("ivo").location_id,
            render_params={"target_id": "tess", "participant_roles": {
                "mira": "companion", "ivo": "leader", "tess": "rescue_target",
            }},
        )
        sim.advance_days(1)
        sim = Simulator.from_dict(deepcopy(sim.to_dict()))
        before = deepcopy(sim.to_dict())
        world = sim.world
        mira = world.get_character_by_id("mira")
        assert "return rescue" not in " ".join(_relationship_history_lines(world, mira))
        expected = [{"earlier": first.record_id, "later": second.record_id}]
        for key in ("tess", "ivo"):
            actor = world.get_character_by_id(key)
            assert "return rescue" in " ".join(_relationship_history_lines(world, actor))
            line = _relationship_memory_lines(world, actor)[0]
            assert line not in _relationship_memory_lines(world, mira)
            assert world.location_name(second.location_id) in line
            assert all(world.get_character_by_id(person).name in line for person in ("tess", "ivo"))
            result = FantasyAppService(sim).handle_command({"command": "get_writer_history", "writer_id": key})
            assert result.data["reciprocal_rescues"] == expected
            history = writer_history(sim, key)
            for since, count in [(None, 1), (first.absolute_day, 1), (second.absolute_day, 0)]:
                ctx = _ctx()
                print_writer_history(sim, ctx, history, since=since)
                assert ctx.out.text.count(line) == count
        assert sim.to_dict() == before


def test_a_companion_a_contradictory_role_or_a_second_trip_in_the_same_direction_is_not_a_reversal():
    from fantasy_simulator.world_event.models import WorldEventRecord
    from fantasy_simulator.world_history.witnesses import reciprocal_rescues

    def rescue(day, a, b, **extra):
        return WorldEventRecord(
            kind="adventure_rescued", absolute_day=day, primary_actor_id=a,
            secondary_actor_ids=[b, "mira"], render_params={"target_id": b, **extra},
        )

    first = rescue(1, "tess", "ivo")
    next_trip = rescue(20, "tess", "ivo")
    reversal = rescue(25, "ivo", "tess")
    again = rescue(27, "ivo", "tess")
    wrong = rescue(23, "ivo", "tess", participant_roles={"ivo": "leader", "mira": "rescue_target"})
    records = [first, next_trip, wrong, reversal, again]
    assert list(reciprocal_rescues(records, "tess")) == [(next_trip, reversal)]
    assert not list(reciprocal_rescues(records, "mira"))
    assert not list(reciprocal_rescues([first, rescue(1, "ivo", "tess")], "ivo"))
    assert not list(reciprocal_rescues([reversal, first], "ivo"))
