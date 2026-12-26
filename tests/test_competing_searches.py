"""A second order creates a deadline only while it can reach the same resource."""

from copy import deepcopy

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.app.exploration import exploration_leaders, exploration_options, start_exploration
from fantasy_simulator.app.watch import advance_until_watch
from fantasy_simulator.assets.models import AssetRef
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_adventures import prompt_adventure_option
from fantasy_simulator.ui.screen_simulation import _build_default_world
from fantasy_simulator.world_event.rendering import render_event_record
from tests.test_adventure_decisions import _ctx


def _dispatch(sim, leader, site, resource="lore_fragment"):
    plan = next(p for p in exploration_options(sim, leader.char_id) if p.destination == site)
    return start_exploration(sim, plan, resource)


def _pair(*, target="lore_fragment", together=False):
    sim = Simulator(_build_default_world(12, 3), seed=1003, world_changes_per_year=1)
    first, _, second = exploration_leaders(sim)[:3]
    if together:
        second.location_id = first.location_id
    a = _dispatch(sim, first, "loc_obsidian_crater")
    b = _dispatch(sim, second, "loc_obsidian_crater", target)
    sim.advance_until_decision(60)
    return sim, a, b


@pytest.mark.parametrize(("locale", "option", "found", "expected"), [
    ("ja", "1", 39, 17),
    ("en", "2", 46, 39),
])
def test_priority_can_flip_on_the_same_save_without_reserving_the_fragment(locale, option, found, expected):
    with use_locale(locale):
        sim, a, b = _pair()
        assert sim.elapsed_days == 15
        before = deepcopy(sim.to_dict())
        first, = FantasyAppService(sim).handle_command({"command": "get_pending_choices"}).data["choices"]
        rival, = first["competing_searches"]
        assert rival["character_id"] == b.character_id
        assert rival["earliest_days"] == 31 and rival["confirmed"] is False
        assert rival["earlier_options"] == ["press_on"]
        assert sim.to_dict() == before
        ctx = _ctx(option)
        assert prompt_adventure_option(sim, first, ctx)
        assert b.character_name in ctx.out.text and "31" in ctx.out.text and "search." not in ctx.out.text
        sim.advance_until_decision(60)
        second, = sim.get_pending_adventure_choices()
        other, = second["competing_searches"]
        assert other["earliest_days"] == expected and other["confirmed"] is True
        assert other["earlier_options"] == ([] if option == "1" else ["press_on"])
        restored = Simulator.from_dict(sim.to_dict())
        for game in (sim, restored):
            assert game.resolve_adventure_choice(b.adventure_id, "press_on")
        sim.advance_days(120)
        updates = []
        while restored.elapsed_days < sim.elapsed_days:
            update = advance_until_watch(restored, sim.elapsed_days - restored.elapsed_days)
            assert update["days_advanced"] > 0
            updates.extend(update["event_ids"])
        assert restored.to_dict() == sim.to_dict()
        winner, late = (a, b) if option == "1" else (b, a)
        item = sim.world.assets.artifacts["artifact:loc_obsidian_crater:lore"]
        assert item.custodian == item.owner == AssetRef("character", winner.character_id)
        discovery, = [e for e in sim.world.get_events_by_kind("adventure_discovery")
                      if item.artifact_id in e.render_params.get("artifact_ids", [])]
        assert discovery.absolute_day == found
        message, = [e for e in sim.world.get_events_by_kind("adventure_scouted")
                    if e.primary_actor_id == late.character_id]
        assert message.record_id in updates
        assert discovery.record_id in message.cause_event_ids
        assert message.render_params["finder_id"] == winner.character_id
        assert discovery.primary_actor_id not in message.secondary_actor_ids
        assert winner.character_name in render_event_record(message)
        assert tr("assets.kind_lore_fragment") in render_event_record(message)


def test_same_day_is_a_tie_and_retreat_removes_the_competition():
    sim, a, b = _pair(together=True)
    first, second = sim.get_pending_adventure_choices()
    rival, = first["competing_searches"]
    assert rival["earliest_days"] == 24
    assert rival["earlier_options"] == []
    assert rival["same_day_options"] == ["press_on"]
    assert first["character_id"] == a.character_id and second["character_id"] == b.character_id
    assert sim.resolve_adventure_choice(b.adventure_id, "retreat")
    assert not sim.get_pending_adventure_choices()[0].get("competing_searches")


def test_another_resource_is_not_competition():
    sim, _, _ = _pair(target="moon_silver")
    assert not sim.get_pending_adventure_choices()[0].get("competing_searches")


def test_already_claimed_fragment_never_advertises_a_live_chance_at_a_pending_decision():
    sim, a, _ = _pair(together=True)
    # A later party in the same day's batch can claim a copy after this choice was offered.
    ledger = sim.world.assets
    ledger.seed_site(a.destination)
    site = AssetRef("site", a.destination)
    ledger.move_artifact(
        f"artifact:{a.destination}:lore", AssetRef("character", sim.world.characters[-1].char_id), site,
        operation_id="claimed", tick=sim.elapsed_days, reason="discovered",
    )
    choice = sim.get_pending_adventure_choices()[0]
    assert not choice.get("competing_searches")
    for option in ("press_on", "proceed_cautiously"):
        entry = choice["option_estimates"][option]
        assert entry["limit"] == "depleted"
        assert entry["discovery_percent"] is entry["hazard_percent"] is None
    assert choice["option_estimates"]["retreat"]["limit"] is None
    ctx = _ctx("3")
    assert prompt_adventure_option(sim, choice, ctx)
    assert tr("choice.blocked_depleted") in ctx.out.text
    assert a.state == "returning"
