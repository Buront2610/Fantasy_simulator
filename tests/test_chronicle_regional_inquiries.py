"""A trail starts from public history and ends at a specific trench, even before translation."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, study
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.threads import follow
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.ui.chronicle_inquiries import choose_dialect, choose_inquiry, has_inquiries
from fantasy_simulator.ui.chronicle_presenter import thread_title
from fantasy_simulator.ui.screen_chronicles import show_chronicles
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_circulation import two_desks
from tests.test_chronicle_word_routes import EAST, crossing, study_receipt
from tests.test_language_arrivals import _arrive
from tests.test_language_innovations import reopen
from tests.test_market_annals import delivery, journey
from tests.test_regional_dialects import ABBEY, COAST, found


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_choose_a_dated_deposit_without_learning_the_words_or_spending_a_day(locale):
    sim, earlier, origin, key = found()
    later = _arrive(sim, 2, 1051, ABBEY, language="khazic")
    world = sim.world
    speaker = world.characters[1]
    speaker.location_id = COAST
    world.mark_location_visited(COAST)
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        archive = Archive.current(world)
        for number, event in enumerate((earlier, origin, later), 1):
            ctx = _ctx("1", str(number))
            assert choose_dialect(sim, ctx, archive) == Key(event.record_id, ABBEY)
            assert tr("chronicle.dialect_reader", name=speaker.name, site=world.location_name(COAST),
                      score=speaker.known_languages[key]) in ctx.out.text
            assert event.tablets[0].surface not in ctx.out.text
            assert tr("chronicle.young", year=event.year + 150) in ctx.out.text
        ctx = _ctx("7", "1", "3", "", "")
        assert not show_chronicles(sim, ctx)
        assert tr("chronicle.dialects") in ctx.out.text
        assert tr("chronicle.advance", year=later.year + 300) in ctx.out.text
        assert later.tablets[0].surface not in ctx.out.text
        assert sim.to_dict() == before


def test_an_excavated_dialect_text_is_easy_to_find_and_keeps_its_trench_number():
    sim, _, _, _ = found()
    world = sim.world
    _arrive(sim, 2, 1051, ABBEY, language="khazic")
    event = _arrive(sim, 2, 1051, ABBEY, language="khazic")
    key = Key(event.record_id, ABBEY)
    world.year += 150
    actor = world.characters[2]
    excavate(sim, next(p for p in excavation_options(sim, actor.char_id) if p.key == key))
    world.characters[1].injury_status = "serious"
    archive = Archive.current(world)
    ctx = _ctx("1", "3")
    assert choose_dialect(sim, ctx, archive) == key
    assert tr("chronicle.dialect_deposit", year=1051, site=world.location_name(ABBEY), number=2,
              role=tr("chronicle.phase_later"), status=tr("chronicle.unread")) in ctx.out.text
    assert tr("chronicle.no_dialect_reader") in ctx.out.text
    assert event.tablets[0].surface not in ctx.out.text


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_market_inquiry_finds_both_sides_without_naming_the_goods_or_the_carrier(locale):
    sim, event = delivery()
    archive = Archive.current(sim.world)
    assert not has_inquiries(archive, event.year + 149)
    sim.world.year += 150
    with use_locale(locale):
        found = set()
        for option in ("1", "2"):
            ctx = _ctx("1", option)
            found.add(choose_inquiry(sim, ctx, archive))
            assert tr("chronicle.ask.market") in ctx.out.text
            assert all(t.surface not in ctx.out.text for t in event.tablets)
            assert "セラ" not in ctx.out.text and "塩" not in ctx.out.text and "salt" not in ctx.out.text.lower()
        assert found == {Key(event.record_id, t.site_id) for t in event.tablets}


def test_a_published_receipt_leads_to_the_same_carrier_and_to_the_road_that_changed_the_word():
    sim, key = study_receipt()
    world = sim.world
    first = world.get_event_by_id(key.source_id)
    subsequent = reopen(world, first.render_params["consignment"]["route"])
    trip = journey(sim, world.characters[0], EAST)
    archive = Archive.current(world)
    links = follow(archive, key)
    assert any(t.reason == "road" and t.event == subsequent for t in links)
    source = next(t for t in links if t.reason == "word_source")
    assert source.event.kind == "route_reopened" and source.event != subsequent
    assert source.event.record_id in first.render_params["word_passage"]["words"]
    assert world.location_name(source.event.render_params["from_location_id"]) in thread_title(world, source)
    link = next(t for t in links if t.reason == "life" and t.event == trip)
    title = thread_title(world, link)
    assert world.location_name(EAST) in title
    assert all(t.surface not in title for t in trip.tablets)


def test_a_road_record_also_leads_forward_to_the_merchant_on_the_other_route():
    sim, opening, trip = crossing()
    world = sim.world
    world.year += 200
    reader = world.characters[1]
    reader.location_id = opening.location_id
    reader.known_languages = {"aethic_common": 90}
    key = Key(opening.record_id, opening.location_id)
    excavate(sim, next(p for p in excavation_options(sim, reader.char_id) if p.key == key))
    study(sim, key, reader.char_id)
    carrier = next(t for t in follow(Archive.current(world), key) if t.reason == "word_carrier")
    assert carrier.event == trip and len(carrier.copies) == 2
    assert world.location_name(trip.location_id) in thread_title(world, carrier)
    assert all(t.surface not in thread_title(world, carrier) for t in trip.tablets)


def test_the_market_inquiry_still_works_after_one_team_publishes():
    sim, publication, key, _, _ = two_desks()
    archive = Archive.current(sim.world)
    ctx = _ctx("1", "1")
    assert choose_inquiry(sim, ctx, archive) == key
    assert tr("chronicle.published") in ctx.out.text and tr("chronicle.unread") in ctx.out.text
    assert publication.render_params["name"] not in ctx.out.text
    assert archive.originals[key].tablet.surface not in ctx.out.text
