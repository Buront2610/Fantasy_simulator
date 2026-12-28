"""Play the archive as a researcher. The UI must earn the translation that it displays."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import excavation_options, excavate, preview, study
from fantasy_simulator.app.crossroads import new_crossroads
from fantasy_simulator.chronicles.archive import Archive, Key, citation
from fantasy_simulator.chronicles.grammar import read_text, scribal_grammar
from fantasy_simulator.chronicles.threads import follow, milestones, transmission
from fantasy_simulator.i18n import get_locale, tr, use_locale
from fantasy_simulator.language.state import LanguageEvolutionRecord
from fantasy_simulator.persistence.save_load import save_simulation
from fantasy_simulator.ui.chronicle_actions import choose
from fantasy_simulator.ui.chronicle_presenter import dictionary, show_page, status
from fantasy_simulator.ui.screen_chronicles import show_chronicles
from fantasy_simulator.ui.screen_crossroads import start_crossroads
from fantasy_simulator.ui.screen_studies import show_studies
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_history.retention import compact_world_history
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
        assert tr("chronicle.rejected_name", guess="Thorkazdum") in ctx.out.text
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


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_public_battle_lead_earns_the_first_account_without_hinting_at_a_winner(locale):
    sim, battle, *_ = _game()
    with use_locale(locale):
        menu = _ctx("")
        assert not show_chronicles(sim, menu)
        row, = (line for line in menu.out.text.splitlines() if tr("chronicle.inquiries") in line)
        option = row.partition(".")[0].strip()
        before = deepcopy(sim.to_dict())
        ctx = _ctx(option, "1", "", "")
        assert not show_chronicles(sim, ctx) and sim.to_dict() == before
        assert tr("chronicle.ask.battle") in ctx.out.text
        assert all(t.surface not in ctx.out.text for t in battle.tablets)
        assert all(tr("chronicle.text." + t.frame_key.removeprefix("annals_"), **dict(t.names)) not in ctx.out.text
                   for t in battle.tablets)
        assert "Ignore this unreliable tale" not in ctx.out.text

        # Local deposits first, in site order, independent of who won.
        first = min(t.site_id for t in battle.tablets[:2])
        ctx = _ctx(option, "1", "1", "1", "1", "", "")
        assert show_chronicles(sim, ctx) and sim.elapsed_days == 1
        key, = Archive.current(sim.world).unread()
        assert key == Key(battle.record_id, first)
        assert all((t.surface in ctx.out.text) == (t.site_id == first) for t in battle.tablets)
        sim, *_ = _game(years=149)
        menu = _ctx("")
        assert not show_chronicles(sim, menu) and tr("chronicle.inquiries") not in menu.out.text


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


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_chronicles_cli_explains_missing_saves_in_requested_language(tmp_path, capsys, locale):
    with use_locale("en" if locale == "ja" else "ja"):
        with pytest.raises(SystemExit) as exc:
            start_crossroads(["--chronicles", str(tmp_path / "missing.json"), "--lang", locale], _ctx())
        assert exc.value.code == 2 and get_locale() == locale
        assert tr("load_failed", error=tr("load_error_missing")) in capsys.readouterr().err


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


def test_a_foreign_reader_becomes_another_generations_subject_with_a_link_to_the_exact_original():
    sim, battle, a, b = _game()
    plan, = excavation_options(sim, a.char_id)
    key = citation(excavate(sim, plan))
    assert not study(sim, key, a.char_id).tablets
    assert not study(sim, key, a.char_id).tablets
    assert not study(sim, key, a.char_id, "Thorkazdum").tablets
    reading = study(sim, key, a.char_id, "Thelbryn")
    tablet, = reading.tablets
    assert tablet.culture_key == a.culture_key != battle.tablets[0].culture_key
    assert tablet.language_key == "khazic" and tablet.frame_key == "annals_reading"
    assert a.name in tablet.surface and "Thelbryn" in tablet.surface
    archive = Archive.current(sim.world)
    commemoration, = (t for t in follow(archive, key) if t.reason == "interpreter")
    later, = commemoration.copies
    assert later.site_id == tablet.site_id
    assert transmission(archive) == []
    assert status(sim.world, archive, later) == tr("chronicle.young", year=1450)
    with pytest.raises(ValueError):
        follow(archive, later)

    b.location_id = tablet.site_id
    sim.world.mark_location_visited(b.location_id)
    sim.world.year += 149
    assert not excavation_options(sim, b.char_id)
    sim.world.year += 1
    sim = _reload(sim)
    excavation = next(o for o in excavation_options(sim, b.char_id) if o.key == later)
    find = excavate(sim, excavation)
    assert find.primary_actor_id == b.char_id and b.culture_key != tablet.culture_key
    for _ in range(5):
        r = preview(sim, later, b.char_id)
        final = study(sim, later, b.char_id, r.answer if r.choices else None)
        if final.render_params["chronicle"]["published"]:
            break
    assert final.tablets[0].culture_key == b.culture_key
    assert a.name in r.text.translation("en") and "tablet" in r.text.translation("en")
    compact_world_history(sim.world, max_event_records=1, recent_years=0)
    archive = Archive.current(_reload(sim).world)
    link = follow(archive, later)[0]
    assert link.reason == "source" and link.copies == (key,)
    assert archive.originals[link.copies[0]].tablet == battle.tablets[0]
    assert transmission(archive) == [(key, later)]
    before = deepcopy(sim.to_dict())
    ctx = _ctx("7", "1", "1", "", "")
    assert not show_chronicles(sim, ctx)
    assert "1000 → 1300 → 1450" in ctx.out.text
    assert tablet.surface in ctx.out.text and battle.tablets[0].surface in ctx.out.text
    assert final.tablets[0].surface not in ctx.out.text
    assert a.name in ctx.out.text and b.name in ctx.out.text
    assert before == sim.to_dict()


def test_archive_filters_only_on_visible_labels_and_preserves_the_selected_identity():
    entries = [(i, f"{i + 1000} Oak") for i in range(20)]
    ctx = _ctx("11", "OAK", "10", "12", "1019", "1")
    assert choose(ctx, "years", entries) == 19
    ctx = _ctx("11", "none", "11", "1019", "2", "", "10", "11", "1")
    assert choose(ctx, "years", entries) == 0
    assert tr("chronicle.empty") in ctx.out.text
    assert tr("invalid_input") not in ctx.out.text


def test_watching_the_scribes_is_free_but_will_not_publish_anything_or_expose_yesteryears_tablets():
    sim, event, *_ = _game(years=0)
    before = deepcopy(sim.to_dict())
    ctx = _ctx("5", "1", "")
    assert not show_chronicles(sim, ctx)
    assert all(t.surface in ctx.out.text for t in event.tablets)
    assert tr("chronicle.wet", year=1150) in ctx.out.text
    assert sim.to_dict() == before
    sim.world.year += 1
    ctx = _ctx("")
    assert not show_chronicles(sim, ctx)
    assert tr("chronicle.fresh") not in ctx.out.text and event.tablets[0].surface not in ctx.out.text
    archive = Archive.current(sim.world)
    assert not archive.words and not archive.finds and not archive.published


def test_glossary_compares_the_attested_historical_form_with_current_speech_not_a_reconstructed_ancestor():
    sim, event, a, _ = _game()
    world = sim.world
    key = citation(excavate(sim, excavation_options(sim, a.char_id)[0]))
    text = read_text(scribal_grammar(world), event.tablets[0], event.year)
    token, = [t for t in text.tokens if t.root_keys == ("at",)]
    assert token.underlying[0] != token.surface
    assert preview(sim, key, a.char_id).forms["at"] == token.surface
    study(sim, key, a.char_id)
    study(sim, key, a.char_id)
    change = LanguageEvolutionRecord(world.year, "sindral", "s", "th")
    world._apply_language_evolution_record(change)
    world.language_evolution_history.append(change)
    saved = _reload(sim).world
    archive = Archive.current(saved)
    assert ("sindral", "at", token.surface) in archive.words
    modern = scribal_grammar(saved).lexeme("sindral", "at", year=saved.year).surface
    assert token.surface != modern
    assert any(token.surface in row and modern in row and "1000" in row for _, row in dictionary(saved, archive))


def test_rewording_a_display_gloss_cannot_invalidate_a_saved_original(monkeypatch):
    from fantasy_simulator.i18n.ja import TEXT_JA

    sim, event, a, _ = _game()
    key = citation(excavate(sim, excavation_options(sim, a.char_id)[0]))
    study(sim, key, a.char_id)
    monkeypatch.setitem(TEXT_JA, "chronicle.verb.defeat", "打ち破る")
    world = _reload(sim).world
    tablet = Archive.current(world).originals[key].tablet
    assert tablet == event.tablets[0]
    assert "打ち破る" in read_text(scribal_grammar(world), tablet, event.year).lines("ja")[2]


def test_follow_a_recent_event_to_its_anniversary_without_revealing_the_inscriptions_or_awarding_a_reading():
    sim, event, *_ = _game(years=149)
    before = deepcopy(sim.to_dict())
    ctx = _ctx("5", "1", "", "")
    assert not show_chronicles(sim, ctx)
    assert tr("chronicle.future_risk", years=151) in ctx.out.text
    assert before == sim.to_dict()

    ctx = _ctx("5", "1", "1", "", "")
    assert show_chronicles(sim, ctx)
    assert sim.elapsed_days == 151 * sim.world.days_per_year
    assert sim.world.year == 1300
    assert tr("chronicle.arrival", year=event.year, now=1300) in ctx.out.text
    assert all(t.surface not in ctx.out.text for t in event.tablets)
    archive = Archive.current(_reload(sim).world)
    assert not archive.finds and not archive.words
    assert [o.tablet for o in archive.buried(sim.world.year) if o.event.record_id == event.record_id] == list(
        event.tablets
    )


def test_cannot_delegate_an_expedition_or_its_pending_choice_by_following_a_younger_record():
    sim, _, actor, _ = _game(local=False)
    excavate(sim, excavation_options(sim, actor.char_id)[0])
    _battle(sim.world)
    for _ in range(2):
        ctx = _ctx("7", "")
        before = deepcopy(sim.to_dict())
        assert not show_chronicles(sim, ctx)
        assert tr("chronicle.finish_trip") in ctx.out.text
        assert sim.to_dict() == before
        sim.advance_until_decision(90)
        assert sim.get_pending_adventure_choices()


def test_unfinished_work_cannot_cite_an_unearned_result():
    sim, event, a, _ = _game()
    dig = excavate(sim, excavation_options(sim, a.char_id)[0])
    dig.cause_event_ids.append(event.record_id)
    with pytest.raises(ValueError, match="hidden source"):
        sim.to_dict()
    dig.cause_event_ids.clear()
    note = study(sim, citation(dig), a.char_id)
    note.cause_event_ids.append(event.record_id)
    with pytest.raises(ValueError, match="Unpublished"):
        sim.to_dict()
