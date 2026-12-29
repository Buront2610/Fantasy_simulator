"""A pair of arrivals is discoverable by age, and readable only after both translations."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import study
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.threads import Thread
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_inquiries import choose_inquiry, has_inquiries
from fantasy_simulator.ui.chronicle_presenter import show_page, thread_title
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_quotes import _homecoming
from tests.test_chronicle_words import _dig
from tests.test_language_arrivals import CITY, KEEP, _arrive, _game


@pytest.mark.parametrize("locale", ["ja", "en"])
@pytest.mark.parametrize("site", [CITY, KEEP])
def test_an_arrival_inquiry_keeps_dates_distinct_and_respects_unread_accounts(locale, site):
    sim = _game()
    world = sim.world
    first = _arrive(sim, 0, 1000, KEEP)
    second = _arrive(sim, 1, 1040, site)
    archive = Archive.current(world)
    assert not has_inquiries(archive, 1189)
    world.year = 1190
    assert has_inquiries(archive, world.year)
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        both = set()
        for option in ("1", "2"):
            ctx = _ctx("1", option)
            both.add(choose_inquiry(sim, ctx, archive))
            assert tr("chronicle.ask.arrivals", first=1000) in ctx.out.text
            for event in (first, second):
                assert ctx.out.text.count(str(event.year)) == 2
                assert event.render_params["name"] not in ctx.out.text
                assert "‹" not in ctx.out.text and event.tablets[0].surface not in ctx.out.text
        assert both == {Key(first.record_id, KEEP), Key(second.record_id, site)}
        assert before == sim.to_dict()

        a, b = world.characters[:2]
        for actor in (a, b):
            actor.known_languages = {"sindral": 90, "aethic_common": 90}
        one = _dig(sim, a, first)
        study(sim, one, a.char_id)
        two = _dig(sim, b, second)
        ctx = _ctx()
        show_page(world, Archive.current(world), one, ctx)
        assert second.tablets[0].surface not in ctx.out.text
        assert second.render_params["name"] not in ctx.out.text
        assert second.render_params["name"] not in thread_title(world, Thread(second, "life", (two,)))
        study(sim, two, b.char_id)
        for key in (one, two):
            ctx = _ctx()
            show_page(world, Archive.current(world), key, ctx)
            for event in (first, second):
                assert event.tablets[0].surface in ctx.out.text
            assert tr("chronicle.arrival_adopted", year=1040, old="rewuh", word="ne") in ctx.out.text


def test_unrelated_speakers_do_not_start_a_comparison():
    sim = _game()
    _arrive(sim, 0, 1000, KEEP)
    _arrive(sim, 1, 1040, CITY, language="khazic")
    assert not has_inquiries(Archive.current(sim.world), 1300)


@pytest.mark.parametrize("locale", ["ja", "en"])
@pytest.mark.parametrize("speaker,year", [(1, 1050), (2, 1110)])
def test_the_scholar_can_investigate_their_own_arrival_in_a_loan_chain(locale, speaker, year):
    sim, _, key = _homecoming()
    actor = sim.world.characters[speaker]
    actor.known_languages = {"aethic_common": 90, "sindral": 45}
    study(sim, key, actor.char_id)
    restored = Simulator.from_dict(deepcopy(sim.to_dict()))
    world = restored.world
    archive = Archive.current(world)
    with use_locale(locale):
        links = show_page(world, archive, key, _ctx())
        link, = [t for t in links if t.reason == "reader_visit" and t.event.year == year]
        assert link.event.primary_actor_id == actor.char_id and link.copies[0] not in archive.finds
        title = thread_title(world, link)
        assert str(year) in title and actor.name in title and "1350" in title
        assert link.event.tablets[0].surface not in title
        assert all(t.event.primary_actor_id == actor.char_id for t in links if t.reason == "reader_visit")
        scholar = world.get_character_by_id(actor.char_id)
        account = _dig(restored, scholar, link.event)
        scholar.known_languages["sindral"] = 90
        study(restored, account, scholar.char_id)
        links = show_page(world, Archive.current(world), account, _ctx())
        target, = (t for t in links if t.reason == "visitor_study")
        assert target.copies == (key,)
        assert "1000" in thread_title(world, target)


def test_visits_need_a_personal_word_trace_not_just_a_speaker_or_a_name():
    sim, reader, key = _homecoming()
    reader.known_languages = {"aethic_common": 90, "sindral": 45}
    study(sim, key, reader.char_id)
    archive = Archive.current(sim.world)
    # This is the original traveller. Their own tablet cannot point to itself as another discovery.
    for item in archive.originals.values():
        if item.event.kind == "migrant_speech":
            item.event.render_params["name"] = reader.name
    links = show_page(sim.world, archive, key, _ctx())
    assert not any(t.research for t in links)
