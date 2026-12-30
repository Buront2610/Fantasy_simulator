"""A traveller's quoted word survives even if nobody in town adopts it."""

from copy import deepcopy
from dataclasses import replace

import pytest

from fantasy_simulator.app.archaeology import preview, study
from fantasy_simulator.app.teaching import teaching_options
from fantasy_simulator.chronicles.archive import Archive, Key
from fantasy_simulator.chronicles.evidence import validate_research
from fantasy_simulator.chronicles.grammar import FRAMES, scribal_grammar
from fantasy_simulator.chronicles.threads import Thread
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.language.grammar_schema import UtteranceFrame
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.language.syntax import linearize
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_presenter import show_citations, show_page, thread_title
from fantasy_simulator.ui.chronicle_teaching import choose_lesson
from fantasy_simulator.ui.chronicle_words import Entry, entries, loan_route, show_history
from fantasy_simulator.ui.screen_chronicles import _browse
from tests.test_adventure_decisions import _ctx
from tests.test_chronicle_words import WOOD, _dig
from tests.test_language_arrivals import CITY, KEEP, _arrive, _game, population


def _two_sites():
    sim = _game()
    world = sim.world
    visitor = _arrive(sim, 0, 1000, KEEP)
    native = _arrive(sim, 1, 1010, WOOD)
    assert not world.language_evolution_history
    world.year = 1310
    a, b = world.characters[:2]
    left, right = _dig(sim, a, visitor), _dig(sim, b, native)
    a.known_languages = {"aethic_common": 90}
    b.known_languages = {"sindral": 90}
    return sim, (left, a), (right, b)


def test_the_quotation_stays_with_its_title_and_is_never_a_name_or_an_answer():
    sim, (key, actor), _ = _two_sites()
    original = Archive.current(sim.world).originals[key]
    entry = original.event.render_params["arrival_speech"]
    quote = "‹" + entry["form"] + "›"
    grammar = scribal_grammar(sim.world)
    assert quote in original.tablet.surface
    frame = FRAMES[original.tablet.frame_key]
    for order in ("adj_noun", "noun_adj"):
        syntax = replace(grammar.syntax("aethic_common"), adjective_order=order)
        words = linearize(frame, syntax, dict(original.tablet.names))
        roots = [w.root for w in words]
        assert roots.index(quote) == roots.index("traveller") + 1
        assert words[roots.index(quote)].literal == "quote"
    actor.known_languages = {"sindral": 35}
    reading = preview(sim, key, actor.char_id)
    assert reading.known == ("traveller",)
    assert reading.clues["traveller"].kind == "quotation"
    assert reading.unknown and quote not in reading.forms.values()
    with use_locale("ja"):
        ctx = _ctx()
        show_citations(sim.world, Archive.current(sim.world), reading, ctx)
        assert entry["form"] in ctx.out.text and reading.forms["traveller"] in ctx.out.text
    for _ in range(5):
        reading = preview(sim, key, actor.char_id)
        if reading.choices:
            assert len(reading.choices) == 2 and quote not in reading.choices
            assert reading.infer_role() == actor.name
        event = study(sim, key, actor.char_id, reading.infer_role())
        if event.render_params["chronicle"]["published"]:
            break
    assert event.render_params["chronicle"]["published"]
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
@pytest.mark.parametrize("translate_local_first", [True, False])
def test_a_published_bilingual_text_is_a_key_in_either_direction(locale, translate_local_first):
    sim, local, native = _two_sites()
    (source, reader), (key, other) = (local, native) if translate_local_first else (native, local)
    other.known_languages = {}
    assert not preview(sim, key, other.char_id).known
    publication = study(sim, source, reader.char_id)
    assert publication.render_params["chronicle"]["published"]
    reading = preview(sim, key, other.char_id)
    assert reading.known == ("traveller",) and reading.unknown
    assert reading.citations == (publication.record_id,)
    proof = reading.comparisons["traveller"]
    assert bool(proof.source_title) == translate_local_first
    assert bool(proof.target_quote) != translate_local_first
    assert not proof.transfers
    archive = Archive.current(sim.world)
    quoted = archive.originals[local[0]].event.render_params["arrival_speech"]["form"]
    with use_locale(locale):
        ctx = _ctx()
        show_citations(sim.world, archive, reading, ctx)
        assert "‹" + quoted + "›" in ctx.out.text
        first = study(sim, key, other.char_id)
        for _ in range(5):
            if key in Archive.current(sim.world).published:
                break
            study(sim, key, other.char_id, preview(sim, key, other.char_id).infer_role())
        state = sim.to_dict()
        restored = Simulator.from_dict(deepcopy(state)).world
        ctx = _ctx()
        show_page(restored, Archive.current(restored), key, ctx)
        assert "‹" + quoted + "›" in ctx.out.text
        note = next(e for e in state["world"]["event_records"] if e["record_id"] == first.record_id)
        note["render_params"]["chronicle"]["comparisons"]["traveller"]["source_title"] = "unknown"
        with pytest.raises(ValueError, match="Inconsistent tablet evidence"):
            Simulator.from_dict(state)


def test_no_translation_from_an_unpublished_quotation_or_an_unrelated_homograph():
    sim, (source, speaker), (target, reader) = _two_sites()
    world = sim.world
    speaker.known_languages, reader.known_languages = {}, {}
    partial = study(sim, source, speaker.char_id)
    assert "traveller" in partial.render_params["chronicle"]["words"]
    assert not preview(sim, target, reader.char_id).known
    archive = Archive.current(world)
    assert not archive.quotations and not any(entry.quoted for entry in entries(world, archive))
    assert not teaching_options(sim)
    with pytest.raises(ValueError, match="published"):
        show_history(world, archive, Entry(source, "traveller", "", True), _ctx())
    quoted = dict(Archive.current(world).originals[source].tablet.names)["word"]
    world.language_evolution_history.append(Change(
        world.year, "sindral", kind="lexical", payload={"root_key": "traveller", "form": quoted},
    ))
    # Start a fresh dig to exclude the first scholar's own notes.
    fresh = _game()
    e = _arrive(fresh, 0, 1000, KEEP)
    fresh.world.year = 1310
    fresh.world.language_evolution_history.extend(world.language_evolution_history)
    actor = fresh.world.characters[0]
    key = _dig(fresh, actor, e)
    actor.known_languages = {"sindral": 90}
    assert "traveller" not in preview(fresh, key, actor.char_id).known


def _homecoming():
    sim = _game()
    world = sim.world
    first = _arrive(sim, 0, 1000, KEEP)
    _arrive(sim, 1, 1030, CITY)
    world.language_evolution_history.append(Change(1040, "aethic_common", "e", "i"))
    for index, year in [(1, 1050), (2, 1110)]:
        migrant = world.characters[index]
        migrant.known_languages = {"aethic_common": 90}
        migrant.location_id, world.year = WOOD, year
        world.mark_location_visited(WOOD)
        population._record_speech(sim, migrant)
    world.year = 1350
    reader = world.characters[0]
    return sim, reader, _dig(sim, reader, first)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_an_emigrant_word_returns_home_via_a_dated_sound_change(locale):
    sim, reader, key = _homecoming()
    reader.known_languages = {"sindral": 45, "aethic_common": 90}
    reading = preview(sim, key, reader.char_id)
    clue = reading.clues["traveller"]
    assert clue.kind == "quotation_loan" and clue.language == "sindral"
    assert (clue.quotation, clue.modern, clue.transfers) == ("ne", "ni", (1, 3))
    with use_locale(locale):
        ctx = _ctx()
        show_citations(sim.world, Archive.current(sim.world), reading, ctx)
        text = ctx.out.text
        assert "‹ne›" in text and "ne → ni" in text and text.index("1030") < text.index("1040") < text.index("1110")
        note = study(sim, key, reader.char_id)
        state = sim.to_dict()
        world = Simulator.from_dict(deepcopy(state)).world
        archive = Archive.current(world)
        entry, = (e for e in entries(world, archive) if e.quoted)
        assert "‹ne›" in entry.title and entry.key == key
        ctx = _ctx()
        show_history(world, archive, entry, ctx)
        assert "1040" in ctx.out.text and "ne → ni" in ctx.out.text and "1110" in ctx.out.text
        change = next(e for e in state["world"]["event_records"] if e["record_id"] == note.record_id)
        change["render_params"]["chronicle"]["clues"]["traveller"]["transfers"] = [3]
        with pytest.raises(ValueError, match="Invalid tablet text or source"):
            Simulator.from_dict(state)
        archive.published[key].render_params["chronicle"]["clues"]["traveller"]["transfers"] = [3]
        with pytest.raises(ValueError, match="Inconsistent tablet evidence"):
            validate_research(world, scribal_grammar(world), characters=True)


def test_a_reader_speaking_only_the_intermediate_language_stops_at_the_first_loan():
    sim, reader, key = _homecoming()
    reader.known_languages = {"aethic_common": 90}
    clue = preview(sim, key, reader.char_id).clues["traveller"]
    assert (clue.language, clue.modern, clue.transfers) == ("aethic_common", "ni", (1,))


@pytest.mark.parametrize("quoted, locale", [(False, "en"), (True, "ja")])
def test_the_teacher_can_choose_whose_word_for_traveller_the_next_generation_will_use(quoted, locale):
    sim, reader, key = _homecoming()
    reader.known_languages = {"sindral": 45, "aethic_common": 90}
    publication = study(sim, key, reader.char_id)
    archive = Archive.current(sim.world)
    tablet = archive.originals[key].tablet
    options = teaching_options(sim)
    local, visitor = (p.lesson for p in options)
    assert not local.quoted and visitor.quoted
    assert (local.original, visitor.original) == ("rewuh", "ne")
    with use_locale(locale):
        ctx = _ctx("2" if quoted else "1", "1")
        assert choose_lesson(sim, ctx, archive)
        assert all(word in ctx.out.text for word in ("rewuh", "ne", "Aethic Common", "Sindral", reader.name))
        assert not teaching_options(sim)
        state = sim.to_dict()
        world = Simulator.from_dict(deepcopy(state)).world
        grammar = scribal_grammar(world)
        loan = world.language_evolution_history[-1]
        source = "sindral" if quoted else "aethic_common"
        expected = visitor if quoted else local
        assert grammar.lexeme("aethic_common", "traveller").surface == expected.form
        assert loan.payload["source_language_key"] == source
        assert loan.payload["source_form"] == expected.original
        event = world.get_event_by_id(loan.cause_event_id)
        assert event.cause_event_ids == [publication.record_id]
        assert expected.form in event.tablets[0].surface.split()
        assert Archive.current(world).originals[key].tablet == tablet
        route = loan_route(world, [len(world.language_evolution_history)])
        assert expected.original in route and ("Sindral" in route) == quoted
        saved = next(e for e in state["world"]["event_records"] if e["record_id"] == event.record_id)
        saved["render_params"]["lesson"]["quoted"] = not quoted
        with pytest.raises(ValueError, match="teaching|tablet"):
            Simulator.from_dict(state)


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_teaching_directly_from_the_page_shows_only_that_tablet_and_returns_to_the_new_loan(locale):
    sim, (key, reader), (other, second) = _two_sites()
    original = study(sim, key, reader.char_id)
    assert not teaching_options(sim, source=other)
    study(sim, other, second.char_id)
    archive = Archive.current(sim.world)
    options = teaching_options(sim, archive)
    scoped = teaching_options(sim, archive, source=key)
    assert scoped and scoped == [plan for plan in options if plan.source == key] and len(scoped) < len(options)
    visitor = next(plan for plan in scoped if plan.lesson.quoted)
    with use_locale(locale):
        before = deepcopy(sim.to_dict())
        links = show_page(sim.world, archive, key, _ctx())
        action, plan = str(len(links) + 1), str(scoped.index(visitor) + 1)
        ctx = _ctx(action, plan, "", "")
        assert not _browse(sim, ctx, key)
        assert sim.to_dict() == before
        ctx = _ctx(action, plan, "1", "")
        assert _browse(sim, ctx, key)
        lesson, = sim.world.get_events_by_kind("word_taught")
        assert lesson.render_params["lesson"]["quoted"]
        assert lesson.cause_event_ids == [original.record_id]
        assert tr("chronicle.teach_page") in ctx.out.text
        where = sim.world.location_name(lesson.location_id)
        assert tr("chronicle.lesson", site=where, year=lesson.year) in ctx.out.text


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_two_translations_by_the_same_person_in_one_year_show_their_respective_findspots(locale):
    sim, (keep, reader), (wood, _) = _two_sites()
    reader.known_languages["sindral"] = 90
    titles = []
    with use_locale(locale):
        for key in (keep, wood):
            record = study(sim, key, reader.char_id)
            assert record.render_params["chronicle"]["published"]
            thread = Thread(record, "life", tuple(Key(record.record_id, t.site_id) for t in record.tablets))
            title = thread_title(sim.world, thread)
            assert reader.name in title and sim.world.location_name(key.site_id) in title
            assert str(record.render_params["layer"]) in title and str(sim.world.year) in title
            titles.append(title)
    assert titles[0] != titles[1]


@pytest.mark.parametrize("regional,host", [(False, KEEP), (True, CITY)])
def test_the_quote_is_dropped_when_the_host_has_already_adopted_this_pronunciation(regional, host):
    sim = _game()
    bundle = sim.world.setting_bundle
    bundle.world_definition.regional_annals = regional
    sim.world.apply_setting_bundle(bundle)
    _arrive(sim, 0, 1000, KEEP)
    wave = _arrive(sim, 1, 1030, CITY)
    later = _arrive(sim, 2, 1060, host)
    assert "‹" in wave.tablets[0].surface
    assert "‹" not in later.tablets[0].surface
    assert later.tablets[0].frame_key == "annals_arrival"
    with pytest.raises(ValueError):
        UtteranceFrame("bad", "come", {"agent": "$person", "agent_quote": "$word"})
    with pytest.raises(ValueError):
        UtteranceFrame("bad", "come", {"agent": "$person", "agent_title": "traveller", "agent_quote": "road"})


def test_hearing_one_visitor_does_not_mean_the_capitals_later_borrowing_has_reached_the_keep():
    sim = _game()
    first = _arrive(sim, 0, 1000, KEEP)
    _arrive(sim, 1, 1030, CITY)
    later = _arrive(sim, 2, 1060, KEEP)
    assert later.tablets[0].frame_key == "annals_arrival_quote"
    assert later.tablets[0].retained == (("traveller", 0),)
    assert dict(first.tablets[0].names)["word"] == dict(later.tablets[0].names)["word"]
    assert Simulator.from_dict(sim.to_dict()).to_dict() == sim.to_dict()
