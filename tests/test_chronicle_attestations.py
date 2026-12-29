"""A real lesson can lead to later uses elsewhere. Hidden witnesses remain unread."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import preview, study
from fantasy_simulator.app.teaching import teach, teaching_options
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.attestations import attestations
from fantasy_simulator.chronicles.grammar import scribal_grammar
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.simulation import Simulator, population
from fantasy_simulator.ui.chronicle_presenter import show_page, thread_title
from fantasy_simulator.ui.screen_chronicles import _browse
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_quotes import _homecoming
from tests.test_chronicle_words import WOOD, _dig
from tests.test_language_arrivals import KEEP, _arrive


def _taught():
    sim, reader, key = _homecoming()
    reader.known_languages = {"sindral": 45, "aethic_common": 90}
    study(sim, key, reader.char_id)
    plan = next(p for p in teaching_options(sim) if p.lesson.quoted)
    lesson = teach(sim, plan)
    world = sim.world
    world.language_evolution_history.append(Change(1390, "aethic_common", "e", "a"))
    return sim, reader, lesson


def _read(sim, reader, event):
    key = _dig(sim, reader, event)
    for _ in range(8):
        if key in Archive.current(sim.world).published:
            return key
        study(sim, key, reader.char_id, preview(sim, key, reader.char_id).infer_role())
    pytest.fail("Unpublished example")


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_a_lesson_points_to_the_right_trench_even_when_two_originals_are_identical(locale):
    sim, reader, lesson = _taught()
    world = sim.world
    example = _arrive(sim, 1, 1410, KEEP)
    world.language_evolution_history.append(Change(
        1420, "aethic_common", kind="lexical", payload={"root_key": "traveller", "form": "na"},
    ))
    homograph = _arrive(sim, 1, 1440, KEEP)
    assert example.tablets[0].surface == homograph.tablets[0].surface
    world.year = 1520
    with use_locale(locale):
        taught = _read(sim, reader, lesson)
        archive = Archive.current(world)
        key = Key(example.record_id, KEEP)
        with pytest.raises(ValueError, match="Missing publication"):
            list(attestations(scribal_grammar(world), archive, key))
        links = show_page(world, archive, taught, _ctx())
        link, = (t for t in links if t.reason == "later_use")
        assert link.copies == (key,) and link.forms is None
        assert "1410" in thread_title(world, link)
        before = deepcopy(sim.to_dict())
        ctx = _ctx(str(links.index(link) + 1), "1", "")
        assert not _browse(sim, ctx, taught)
        assert tr("chronicle.future_risk", years=190) in ctx.out.text
        assert example.tablets[0].surface not in ctx.out.text
        assert example.render_params["name"] not in ctx.out.text
        assert before == sim.to_dict()
        world.year = 1660
        assert _read(sim, reader, example) == key
        saved = Simulator.from_dict(sim.to_dict()).world
        archive = Archive.current(saved)
        back, = (t for t in show_page(saved, archive, key, _ctx()) if t.reason == "earlier_lesson")
        assert back.copies == (taught,) and back.forms == ("ne", "na")
        again, = (t for t in show_page(saved, archive, taught, _ctx()) if t.reason == "later_use")
        assert again.forms == back.forms and again.copies == (key,)


def test_a_traveller_quoting_the_taught_word_abroad_also_leaves_a_trail():
    sim, reader, lesson = _taught()
    world = sim.world
    speaker = world.characters[1]
    speaker.location_id, world.year = WOOD, 1410
    speaker.known_languages = {"aethic_common": 90}
    world.mark_location_visited(WOOD)
    population._record_speech(sim, speaker)
    example = world.event_records[-1]
    assert "‹na›" in example.tablets[0].surface
    world.year = 1660
    key = _read(sim, reader, lesson)
    reader.location_id = WOOD
    used = _read(sim, reader, example)
    archive = Archive.current(world)
    link, = (t for t in show_page(world, archive, key, _ctx()) if t.reason == "later_use")
    assert link.copies == (used,) and link.forms == ("ne", "na")
    assert Simulator.from_dict(sim.to_dict()).world.year == 1660
