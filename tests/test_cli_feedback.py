"""Regression tests for what a player sees before a choice and after a reload."""

import sys

import pytest

from fantasy_simulator.adventure import AdventureRun
from fantasy_simulator.adventure.hazards import resolve_nonfatal_adventure_injury
from fantasy_simulator.character import Character
from fantasy_simulator.grey_pass import act, new_game, views
from fantasy_simulator.i18n import get_locale, set_locale, tr
from fantasy_simulator.main import main
from fantasy_simulator.persistence.save_load import save_simulation
from fantasy_simulator.ui.screen_cargo import request_cargo_transport
from fantasy_simulator.ui.screen_simulation import _live_adventure_status_line
from fantasy_simulator.ui.ui_context import UIContext
from fantasy_simulator.world_map.display_width import display_width
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_cargo import cargo_world  # noqa: F401


@pytest.fixture(autouse=True)
def restore_locale():
    before = get_locale()
    yield
    set_locale(before)


@pytest.mark.parametrize("lang,warning", [("ja", "真相を含む"), ("en", "spoilers")])
def test_dispatch_board_warns_before_orders_and_fits_a_56_by_24_terminal(lang, warning):
    set_locale(lang)
    game = new_game()
    start = views.board(game, width=56)
    assert warning in " ".join(start)
    assert tr("gp.fact_sites") not in " ".join(start)
    assert tr("gp.order_limit") not in start
    act(game, "wait")
    before = game.to_dict()
    rows = views.board(game, width=56)
    assert len(rows) + 2 <= 24  # separator + prompt
    assert all(display_width(row) <= 56 for row in rows)
    assert rows.index(tr("gp.urgent")) < rows.index(tr("gp.last_departure", keys="[8] [9]"))
    assert rows.index(tr("gp.order_limit")) < next(i for i, row in enumerate(rows) if row.startswith("1 "))
    assert game.to_dict() == before
    act(game, "watch")
    assert game.events["start.rescue"].day == game.events["start.freight"].day == 4
    assert game.events["rescue"].day == 20 and game.events["freight"].day == 21
    assert tr("gp.order_limit") not in views.board(game)


@pytest.mark.parametrize("script,last,late", [
    ("wait freight", None, 1),  # rescue is now a day late
    ("elder wait survey wait", "8", 1),  # the absent guide delays only the rescue
    ("pledge elder wait rub wait survey wait wait repair wait", None, 0),  # restored road, day 11
    ("pledge elder wait rub wait survey wait wait repair wait rescue", "8", 0),
])
def test_latest_departure_uses_current_trip_including_prep_and_unloading(script, last, late):
    game = new_game()
    for action in script.split():
        act(game, action)
    board = views.board(game)
    assert tr("gp.order_limit") not in board
    if last:
        assert tr("gp.last_departure", keys=f"[{last}]") in board
    else:
        assert tr("gp.last_departure", keys="").strip() not in " ".join(board)
    assert sum(tr("gp.late") in line for line in board) == late


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_tag_only_family_survives_a_change_in_score_order_and_a_five_person_preview(lang):
    set_locale(lang)
    tags = {key: ["friend"] for key in "fedcb"}
    tags["child"] = ["child", "family"]
    hero = Character("Parent", 40, "Male", "Human", "Warrior", relation_tags=tags,
                     relationships={key: 1 for key in "bcdef"})
    names = {key: key.upper() for key in tags}
    before = hero.to_dict()
    block = hero.stat_block(char_name_lookup=names)
    assert hero.to_dict() == before
    assert tr("relations_preview", shown=5, total=6) in block
    assert "    CHILD:" in block and "    F:" not in block
    restored = Character.from_dict(before)
    assert restored.stat_block(char_name_lookup=names) == block
    assert restored.stat_block() == hero.stat_block()


@pytest.mark.parametrize("actions,warning", [
    ([], False),
    (["simulation_summary"], False),
    (["save_snapshot", "cancel"], False),
    (["advance_1_day"], True),
    (["advance_1_day", "save_snapshot", "cancel"], True),
    (["advance_1_day", "save_snapshot", "overwrite"], False),
])
def test_main_tracks_actual_changes_after_load(tmp_path, monkeypatch, cargo_world, actions, warning):  # noqa: F811
    monkeypatch.setattr(sys, "argv", ["fantasy_simulator"])
    sim, _ = cargo_world
    path = tmp_path / "game.json"
    assert save_simulation(sim, str(path))
    before = path.read_bytes()
    inp = ScriptedInputBackend(answers=[str(path)] * 2, menu_keys=[
        "load_saved_sim", *actions, "back_to_main", "exit", "exit",
    ])
    out = RecordingRenderBackend()
    with pytest.raises(SystemExit) as status:
        main(UIContext(inp=inp, out=out))
    assert status.value.code == 0
    assert tr("load_succeeded", path=path) in out.text
    assert (tr("unsaved_leave_prompt") in out.text) == warning
    assert (path.read_bytes() != before) == ("overwrite" in actions)


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_cargo_preview_and_cancel_leave_world_untouched(lang, cargo_world):  # noqa: F811
    set_locale(lang)
    sim, carrier = cargo_world
    out = RecordingRenderBackend()
    ctx = UIContext(inp=ScriptedInputBackend(answers=["1", "1", ""]), out=out)
    before = sim.to_dict()
    assert not request_cargo_transport(sim, ctx)
    assert tr("cargo.confirm", name=carrier.name, resource=tr("assets.kind_moon_silver"),
              destination="destination") in out.text
    assert sim.to_dict() == before


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("severity", [0, 1])
def test_combat_narrative_matches_real_injury(lang, severity):
    set_locale(lang)
    hero = Character("Vale", 25, "Male", "Human", "Warrior")
    run = AdventureRun(hero.char_id, hero.name, "home", "pass", 1000)
    result = resolve_nonfatal_adventure_injury(run, hero, "pass", severity_steps=severity,
                                               hazard_name="ambusher", combat_rounds=5)
    wounded = tr("detail_adventure_hazard_combat", name=hero.name, hazard="ambusher", destination="pass", rounds=5)
    assert (wounded in run.detail_log[-1]) == bool(severity)
    assert "ambusher" in run.detail_log[-1] and "5" in run.detail_log[-1]
    assert result.facts[0].kind == ("adventure_injured" if severity else "adventure_encounter")
    assert run.state == "returning" and (hero.injury_status != "none") == bool(severity)


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_daily_status_localizes_supply_and_points_home_on_return(lang, cargo_world):  # noqa: F811
    set_locale(lang)
    sim, hero = cargo_world
    run = AdventureRun(hero.char_id, hero.name, "home", "waypoint", 1000)
    for state, place in (("traveling", "waypoint"), ("exploring", "waypoint"), ("returning", "home")):
        run.state = state
        line = _live_adventure_status_line(sim, run)
        assert tr("state_" + state) in line and tr("supply_full") in line
        assert place in line
        if state == "returning":
            assert "waypoint" not in line
