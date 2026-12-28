"""Play the archive as a researcher. The UI must earn the translation that it displays."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import excavation_options, excavate, preview, study
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.chronicles.archive import Archive, Key, citation
from fantasy_simulator.chronicles.threads import follow, milestones
from fantasy_simulator.i18n import get_locale, tr, use_locale
from fantasy_simulator.persistence.save_load import save_simulation
from fantasy_simulator.ui.chronicle_presenter import show_page
from fantasy_simulator.ui.screen_chronicles import show_chronicles
from fantasy_simulator.ui.screen_crossroads import start_crossroads
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.world_event.models import WorldEventRecord
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_fieldwork import _game, _reload
from tests.test_chronicle_writing import _battle


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_local_expedition_keeps_untouched_accounts_sealed_and_allows_comparison(locale):
    sim, battle, a, b = _game()
    winner, loser, neutral = battle.tablets
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        for n in range(5):
            ctx = _ctx(*["1"] * n, "", "")
            assert not show_chronicles(sim, ctx)
            assert all(t.surface not in ctx.out.text for t in battle.tablets)
        assert sim.to_dict() == before
        ctx = _ctx(*["1"] * 5, "", "")
        assert show_chronicles(sim, ctx) and sim.elapsed_days == 1
        assert winner.surface in ctx.out.text and "…" in ctx.out.text
        won = tr("chronicle.text.victory", **dict(winner.names))
        lost = tr("chronicle.text.loss", **dict(loser.names))
        assert won not in ctx.out.text and lost not in ctx.out.text
        key = Key(battle.record_id, winner.site_id)
        with pytest.raises(ValueError):
            show_page(sim.world, Archive.current(sim.world), key, _ctx())
        with pytest.raises(ValueError):
            follow(Archive.current(sim.world), key)

        # The second scholar starts with a wrong guess and the first completes the reading.
        ctx = _ctx("2", "1", "2", "1", "1", "1", "", "")
        assert show_chronicles(sim, ctx) and tr("chronicle.refuted", name="Thorkazdum") in ctx.out.text
        assert won not in ctx.out.text
        sim = _reload(sim)
        ctx = _ctx("2", "1", "1", "2", "", "")
        assert show_chronicles(sim, ctx) and sim.elapsed_days == 5
        assert won in ctx.out.text and lost not in ctx.out.text and loser.surface not in ctx.out.text
        assert a.name in ctx.out.text and b.name in ctx.out.text
        assert "Ignore this unreliable tale" not in ctx.out.text

        # Open first witness, follow its counterpart, dig, translate by comparison.
        ctx = _ctx("3", "1", "1", "1", "1", "1", "1", "", "")
        assert show_chronicles(sim, ctx) and sim.elapsed_days == 7
        assert won in ctx.out.text and lost in ctx.out.text
        assert tr("chronicle.method.parallel") in ctx.out.text and neutral.surface not in ctx.out.text
        assert len(Archive.current(sim.world).published) == 2
        ctx = _ctx("4", "1", "", "")
        assert not show_chronicles(sim, ctx) and sim.elapsed_days == 7
        assert winner.surface in ctx.out.text or loser.surface in ctx.out.text


def test_distant_expedition_can_be_completed_from_the_archive():
    sim, battle, *_ = _game(local=False)
    ctx = _ctx("1", "1", "1", "1", "1", "5", "")
    assert show_chronicles(sim, ctx) and sim.get_pending_adventure_choices()
    assert not Archive.current(sim.world).finds
    sim = _reload(sim)
    ctx = _ctx("5", "1", "1", "5", "")
    assert show_chronicles(sim, ctx)
    key, = Archive.current(sim.world).unread()
    assert key.source_id == battle.record_id and not sim.get_pending_adventure_choices()


def test_crossroads_opens_a_saved_world_in_the_requested_language_and_can_return_to_studies(tmp_path):
    sim, *_ = _game()
    path = str(tmp_path / "history.json")
    assert save_simulation(sim, path)
    with use_locale("ja"):
        ctx = _ctx("")
        loaded = start_crossroads(["--chronicles", path, "--lang", "en"], ctx)
        assert get_locale() == "en" and tr("chronicle.title", year=1300) in ctx.out.text
        assert loaded.world.to_dict() == sim.world.to_dict()
        ctx = _ctx("")
        assert not show_studies(loaded, ctx)
        row, = (line for line in ctx.out.text.splitlines() if tr("chronicle.menu") in line)
        ctx = _ctx(row.partition(".")[0].strip(), "", "")
        assert not show_studies(loaded, ctx)
        assert tr("chronicle.title", year=1300) in ctx.out.text


def test_section_numbers_persist_and_a_neutral_account_cannot_supply_a_victor():
    sim, battle, a, b = _game()
    sim.world.year = battle.year
    duplicate = _battle(sim.world)
    sim.world.year += 300
    first, second = excavation_options(sim, a.char_id)
    assert (first.number, second.number) == (1, 2)
    assert second.key.source_id == duplicate.record_id
    first_key = citation(excavate(sim, first))
    assert excavation_options(sim, a.char_id) == [second]
    b.location_id = battle.tablets[2].site_id
    sim.world.mark_location_visited(b.location_id)
    key = citation(excavate(sim, excavation_options(sim, b.char_id)[0]))
    for _ in range(5):
        reading = preview(sim, key, b.char_id)
        study(sim, key, b.char_id, reading.answer if reading.choices else None)
        if key in Archive.current(sim.world).published:
            break
    assert key in Archive.current(sim.world).published
    assert preview(sim, first_key, b.char_id).method != "parallel"


def test_reversed_rescue_is_linked_by_people_even_across_different_kinds_of_reports():
    world = new_crossroads().world
    tess, ivo = (world.get_character_by_id(key) for key in ("tess", "ivo"))
    first = world.record_event(WorldEventRecord(
        kind="adventure_rescued", year=world.year, absolute_day=12, location_id="loc_stormwatch_keep",
        primary_actor_id=tess.char_id, secondary_actor_ids=[ivo.char_id],
        render_params={"name": tess.name, "target": ivo.name, "target_id": ivo.char_id},
    ))
    world.year += 35
    other = world.record_event(WorldEventRecord(
        kind="dying_rescued", year=world.year, absolute_day=12400, location_id="loc_thornwood",
        primary_actor_id=tess.char_id, secondary_actor_ids=[ivo.char_id],
        render_params={"name": tess.name, "rescuer": ivo.name},
    ))
    archive = Archive.current(world)
    key = Key(first.record_id, first.tablets[0].site_id)
    archive.published[key] = first
    links = follow(archive, key)
    assert links[0].reason == "same"
    highlight = milestones(links)[0]
    assert highlight.event is other and highlight.reason == "reversed"
    assert all(k.source_id == other.record_id for k in highlight.copies)
