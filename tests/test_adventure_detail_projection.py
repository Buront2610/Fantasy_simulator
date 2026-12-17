"""Old save text is still viewable without contradicting its encounter facts."""

from __future__ import annotations

import pytest

from fantasy_simulator.adventure import AdventureRun
from fantasy_simulator.character import Character
from fantasy_simulator.i18n import get_locale, set_locale, tr_for_locale
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_adventures import _show_adventure_details
from fantasy_simulator.ui.ui_context import UIContext
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend


@pytest.fixture(autouse=True)
def restore_locale():
    original = get_locale()
    yield
    set_locale(original)


@pytest.mark.parametrize("note_language", ["ja", "en"])
@pytest.mark.parametrize("resolved", [False, True])
def test_detail_screen_corrects_retained_legacy_no_injury_but_does_not_rewrite_save(
    tmp_path, note_language, resolved,
):
    world = World()
    origin, destination = list(world.grid.values())[:2]
    hero = Character("Mira", 25, "Female", "Human", "Warrior", location_id=origin.id, char_id="mira")
    world.add_character(hero)
    run = AdventureRun(hero.char_id, hero.name, origin.id, destination.id, world.year, adventure_id="journey")
    run.state = "returning"
    world.add_adventure(run)
    if resolved:
        run.state, run.outcome, run.resolution_year = "resolved", "retreat", world.year
        world.complete_adventure(run.adventure_id)
    facts = {"name": hero.name, "destination": destination.name, "hazard": "ridge ambusher", "rounds": 5}
    world.record_event(WorldEventRecord(
        record_id="unharmed", kind="adventure_encounter", year=world.year, location_id=destination.id,
        primary_actor_id=hero.char_id, summary_key="events.adventure_hazard_unharmed.summary",
        render_params={
            "adventure_id": run.adventure_id, "name": facts["name"], "destination": facts["destination"],
            "hazard_name": facts["hazard"], "combat_rounds": facts["rounds"],
            "injury_status": "minor", "previous_injury": "minor",
        },
    ))
    run.related_event_ids.append("unharmed")
    # Simulate a saved note written before the wording fix, and a genuine injury elsewhere.
    summary = tr_for_locale(note_language, "summary_adventure_hazard_unharmed", **facts)
    old_tail = tr_for_locale(note_language, "detail_adventure_hazard_combat", **facts)
    new_tail = tr_for_locale(note_language, "detail_adventure_hazard_fought", **facts)
    injury = tr_for_locale(note_language, "detail_adventure_injured", **facts)
    unknown = tr_for_locale(note_language, "detail_adventure_hazard_combat", **dict(facts, rounds=2))
    suffix = " The silver ward was spent."  # additional preserved text in the same note
    run.detail_log.extend([
        f"{summary} {old_tail}{suffix}",
        f"{injury} {old_tail}",
        f"{summary} {unknown}",
    ])
    sim = Simulator(world, seed=4)
    set_locale("en" if note_language == "ja" else "ja")
    path = tmp_path / "legacy.json"
    assert save_simulation(sim, str(path))
    before = path.read_bytes()

    loaded = load_simulation(str(path))
    assert loaded is not None
    out = RecordingRenderBackend()
    ctx = UIContext(inp=ScriptedInputBackend(answers=["1"]), out=out)
    _show_adventure_details(loaded, ctx)
    assert f"{summary} {new_tail}{suffix}" in out.text
    assert f"{summary} {old_tail}{suffix}" not in out.text
    assert f"{injury} {old_tail}" in out.text
    assert f"{summary} {unknown}" in out.text
    assert path.read_bytes() == before
    clone = tmp_path / "again.json"
    assert save_simulation(loaded, str(clone))
    assert clone.read_bytes() == before
