"""A translator's earned findings can outlive speakers of both languages."""

from copy import deepcopy

import pytest

from fantasy_simulator.app.archaeology import excavate, excavation_options, preview, study
from fantasy_simulator.chronicles.archive import Archive, Key, citation
from fantasy_simulator.chronicles.decipher import analyse
from fantasy_simulator.chronicles.grammar import scribal_grammar
from fantasy_simulator.chronicles.threads import references
from fantasy_simulator.i18n import tr, use_locale
from fantasy_simulator.language.grammar import LanguageGrammar
from fantasy_simulator.language.state import LanguageEvolutionRecord as Change
from fantasy_simulator.language.word_history import changes_after, surviving_loans
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.chronicle_presenter import reference_titles, show_citations, show_page
from fantasy_simulator.ui.chronicle_words import entries, show_history
from fantasy_simulator.ui.screen_chronicles import _follow, _index
from fantasy_simulator.world import World
from tests.test_adventure_decisions import _ctx
from tests.test_language_arrivals import CITY, KEEP, _arrive, _game
from tests.test_language_loan_history import _borrow, _word

WOOD = "loc_thornwood"


def _dig(sim, reader, source):
    key = Key(source.record_id, source.location_id)
    plan = next(p for p in excavation_options(sim, reader.char_id) if p.key == key)
    assert not plan.travel
    excavate(sim, plan)
    return key


def _relay(*, replace=False):
    sim = _game()
    world = sim.world
    donor = _arrive(sim, 0, 1000, WOOD)
    _arrive(sim, 1, 1010, KEEP)
    _arrive(sim, 2, 1030, CITY)
    loan, = world.language_evolution_history
    if replace:
        world.language_evolution_history.append(Change(
            1030, "aethic_common", kind="lexical", payload={"root_key": "traveller", "form": loan.payload["form"]},
        ))
    later = _arrive(sim, 1, 1045, CITY)
    world.year = 1345
    reader, other = world.characters[:2]
    other.known_languages = {}
    source = _dig(sim, reader, donor)
    target = _dig(sim, other, later)
    assert "traveller" not in preview(sim, target, other.char_id).known
    publication = study(sim, source, reader.char_id)
    assert publication.render_params["chronicle"]["published"]
    return sim, other, target, publication


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_a_translation_of_one_event_can_help_a_stranger_read_another_century(locale):
    sim, reader, key, source = _relay()
    world = sim.world
    reading = preview(sim, key, reader.char_id)
    assert reading.known == ("traveller",) and reading.unknown
    proof = reading.comparisons["traveller"]
    assert proof.publication == source.record_id and proof.transfers == (1,) and proof.year == 1000
    assert reading.citations == (source.record_id,)
    archive = Archive.current(world)
    earlier = analyse(archive, key, scribal_grammar(world), {}, world.year, 1, compare_texts=False)
    assert not earlier.known
    with use_locale(locale):
        ctx = _ctx()
        show_citations(world, archive, reading, ctx)
        assert "1030" in ctx.out.text and "1000" in ctx.out.text
        assert ctx.out.text.count(source.render_params["name"]) == 1
        assert world.get_event_by_id(key.source_id).render_params["name"] not in ctx.out.text
        partial = study(sim, key, reader.char_id)
        assert source.record_id in partial.cause_event_ids and key.source_id not in partial.cause_event_ids
        unpublished = Archive.current(world)
        assert not references(unpublished, citation(source))
        with pytest.raises(ValueError, match="Unpublished"):
            references(unpublished, key)
        note = partial
        for _ in range(5):
            if note.render_params["chronicle"]["published"]:
                break
            note = study(sim, key, reader.char_id, preview(sim, key, reader.char_id).infer_role())
        assert note.render_params["chronicle"]["published"]
        state = sim.to_dict()
        world = Simulator.from_dict(deepcopy(state)).world
        ctx = _ctx()
        show_page(world, Archive.current(world), key, ctx)
        assert "1030" in ctx.out.text and source.render_params["name"] in ctx.out.text
        library = Archive.current(world)
        links = references(library, key)
        assert references(library, citation(source)) == links
        link, = links
        assert (link.source.record_id, link.reader.record_id) == (source.record_id, partial.record_id)
        earlier_key, title = reference_titles(world, library, key, links)[0]
        assert earlier_key == citation(source) and proof.form in title and "1000" in title
        later_key, title = reference_titles(world, library, earlier_key, links)[0]
        assert later_key == key and "1045" in title and reader.name in title
        wrong = next(e for e in state["world"]["event_records"] if e["record_id"] == partial.record_id)
        wrong["render_params"]["chronicle"]["comparisons"]["traveller"]["year"] += 1
        with pytest.raises(ValueError, match="Inconsistent tablet evidence"):
            Simulator.from_dict(state)


def test_follow_the_original_used_for_a_word_then_return_without_changing_the_world():
    sim, reader, key, source = _relay()
    for _ in range(6):
        note = study(sim, key, reader.char_id, preview(sim, key, reader.char_id).infer_role())
        if note.render_params["chronicle"]["published"]:
            break
    before = deepcopy(sim.to_dict())
    archive = Archive.current(sim.world)
    for page, other in ((key, citation(source)), (citation(source), key)):
        menu = _ctx("")
        assert _follow(sim, menu, archive, page) == (False, None)
        option = next(line for line in menu.out.text.splitlines() if tr("chronicle.references", count=1) in line)
        ctx = _ctx(option.strip().split(".")[0], "1")
        assert _follow(sim, ctx, archive, page) == (False, other)
        assert "↔" in ctx.out.text
    assert sim.to_dict() == before


def test_a_new_homograph_breaks_the_link_to_the_other_publication():
    sim, reader, key, _ = _relay(replace=True)
    reading = preview(sim, key, reader.char_id)
    assert not reading.known and not reading.comparisons


def test_the_dictionary_follows_the_exact_entry_that_the_player_selected():
    sim, _, _, _ = _relay()
    world, ctx = sim.world, _ctx("3")
    archive = Archive.current(world)
    before = deepcopy(sim.to_dict())
    selected = list(entries(world, archive))[2]
    assert selected.root == "traveller"
    assert _index(sim, ctx, archive, "words") == selected.key
    assert "1030" in ctx.out.text and "Aethic Common" in ctx.out.text
    assert sim.to_dict() == before
    archive.words.clear()
    with pytest.raises(ValueError, match="earned"):
        show_history(world, archive, selected, ctx)


def test_a_language_can_change_its_sound_between_two_separate_records():
    sim = _game()
    world = sim.world
    first = _arrive(sim, 0, 1000, WOOD)
    speaker = world.characters[0]
    original = scribal_grammar(world).lexeme("sindral", "traveller")
    sound = Change(1030, "sindral", original.surface[0], "v")
    world.year = 1030
    assert world._apply_language_evolution_record(sound)
    world.language_evolution_history.append(sound)
    second = _arrive(sim, 1, 1045, WOOD)
    scholar = world.characters[1]
    world.year, scholar.known_languages = 1345, {}
    source, target = _dig(sim, speaker, first), _dig(sim, scholar, second)
    # Teach the old text even if the first scholar cannot recognize every word.
    for _ in range(6):
        note = study(sim, source, speaker.char_id, preview(sim, source, speaker.char_id).infer_role())
        if note.render_params["chronicle"]["published"]:
            break
        assert "traveller" not in preview(sim, target, scholar.char_id).comparisons
    reading = preview(sim, target, scholar.char_id)
    assert reading.comparisons["traveller"].transfers == ()
    assert reading.forms["traveller"] != original.surface
    ctx, archive = _ctx(), Archive.current(world)
    entry = next(e for e in entries(world, archive) if e.root == "traveller")
    show_history(world, archive, entry, ctx)
    assert tr("chronicle.change.sound", year=1030, old=original.surface, new=reading.forms["traveller"]) in ctx.out.text


def test_word_history_keeps_indirect_loans_despite_replacement_and_total_loss():
    definition = World().setting_bundle.world_definition
    history = [_word("khazic", "b")]
    _borrow(definition, history, "sindral", "khazic")
    _borrow(definition, history, "aethic_common", "sindral")
    history.extend([_word("sindral", "la"), Change(1000, "khazic", "b")])
    borrowed = _borrow(definition, history, "khazic", "sindral")
    history.append(_word("khazic", borrowed))
    grammar = LanguageGrammar(definition, history)
    original = grammar.lexeme("khazic", "gate", cursor=1)
    changes = list(changes_after(grammar, original, 1, 1000))
    assert [(c.cursor, c.before, c.after) for c in changes] == [
        (5, "b", None), (6, None, borrowed), (7, borrowed, borrowed),
    ]
    assert changes[1].loan.source.surface == "la"
    word, path = next(surviving_loans(grammar, original, 1000))
    assert word.language_key == "aethic_common" and [step.cursor for step in path] == [2, 3]
    assert not list(surviving_loans(grammar, original, 999))
    with pytest.raises(ValueError, match="written stage"):
        list(changes_after(grammar, original, 7, 1000))
